import json

from odoo import fields, models
from odoo.exceptions import AccessError, ValidationError

from .control import PREFIX
from .cost_profile import ANALYST, require_manager
from .cost_rollup import Frozen
from .cost_source import digest
from .engine import Calculation
from .variance import Comparison


def update(record, **vals):
    super(Frozen, record.sudo()).write(vals)


class Review(models.Model):
    _inherit = PREFIX + "rollup"
    kind = fields.Selection(
        selection_add=[("revision", "Confirmation baseline · revision")],
        ondelete={"revision": "cascade"},
    )
    previous_id = fields.Many2one(PREFIX + "rollup", ondelete="restrict")
    planned_batch = fields.Float(aggregator=None)
    output_factor = fields.Float(aggregator=None)
    review_state = fields.Selection(
        [
            ("draft", "Draft"),
            ("calculated", "Calculated"),
            ("pending", "In Review"),
            ("rejected", "Rejected"),
            ("approved", "Approved"),
        ],
        required=True,
        default="draft",
        index=True,
    )
    scope = fields.Selection(
        [("individual", "Individual MO"), ("batch", "Consolidated batch")]
    )
    assessment = fields.Json()
    comparable = fields.Float(aggregator="sum")
    comparable_unit = fields.Float(aggregator=None)
    unit_variance = fields.Float(aggregator=None)
    volume_effect = fields.Float(aggregator=None)
    variance = fields.Float("Operational variance", aggregator="sum")
    percentage = fields.Char()
    reconciled = fields.Boolean()
    stale = fields.Boolean()
    source_sequence = fields.Integer(aggregator=None)
    decision_sequence = fields.Integer(aggregator=None)

    def _signal_evidence(self):
        # Parent updates make concurrent insertions visible to repeatable-read approval locks.
        if self:
            self.flush_recordset(["source_sequence"])
            self.env.cr.execute(
                "UPDATE gt_mrp_cost_rollup SET source_sequence=COALESCE(source_sequence,0)+1 WHERE id IN %s",
                [tuple(self.ids)],
            )
            self.invalidate_recordset(["source_sequence"])

    effective = fields.Boolean(index=True)
    approved_by = fields.Many2one("res.users", ondelete="restrict")
    approved_at = fields.Datetime()
    classification = fields.Char()
    revision_delta = fields.Float(aggregator=None)
    variance_ids = fields.One2many(PREFIX + "variance", "rollup_id")
    exception_ids = fields.One2many(PREFIX + "exception", "rollup_id")
    log_ids = fields.One2many(PREFIX + "review.log", "rollup_id")
    _current = models.UniqueIndex("(production_key) WHERE effective")
    _working = models.UniqueIndex("(production_key) WHERE review_state != 'approved'")

    def _lock_review(self):
        root = self.parent_id or self
        root.sudo().lock_for_update()
        if self != root:
            self.sudo().lock_for_update()
        self.invalidate_recordset()

    def _authorise(self, manager=True):
        self.ensure_one()
        self.check_access("read")
        if manager:
            require_manager(self.env)
        if (
            not self.env.user.has_group(ANALYST)
            or self.company_id not in self.env.companies
        ):
            raise AccessError("Enabled company and costing access required.")
        return self.with_context({}, allowed_company_ids=[self.company_id.id])

    def _analyse(self, engine, values):
        policy = self.company_id.gt_cost_threshold_ids._snapshot(engine.profiles)
        comparison = Comparison(self, engine, values, policy).run()
        rows = [
            {k: v for k, v in x.items() if k not in ("source_date", "unit")}
            for x in engine.rows
        ]
        return comparison, digest(
            [
                self.fingerprint,
                rows,
                values,
                comparison.result,
                comparison.lines,
                comparison.issues,
            ]
        )

    def _insert(self, model, rows):
        if rows:
            target = self.env[PREFIX + model].sudo()
            return super(Frozen, target).create(
                [
                    dict(
                        row,
                        rollup_id=self.id,
                        company_id=self.company_id.id,
                        currency_id=self.currency_id.id,
                    )
                    for row in rows
                ]
            )

    def _event(self, name, reason="", previous=None, local_production_id=False, **data):
        self._insert(
            "review.log",
            [
                {
                    "name": name,
                    "local_production_id": local_production_id,
                    "actor": self.env.uid,
                    "reason": reason,
                    "previous": previous or self.review_state,
                    "resulting": self.review_state,
                    "fingerprint": self.inputs_hash,
                    "evidence": dict(data, scope=self.scope, quality=self.quality),
                }
            ],
        )

    def _transition(self, state, event, reason="", **values):
        before = self.review_state
        update(self, review_state=state, **values)
        self._event(
            event,
            reason,
            before,
            issues=self.exception_ids.filtered(lambda e: e.status != "resolved").ids,
        )

    def _publish(self, c):
        latest = {}
        for event in self.log_ids.sorted("id"):
            if event.member_key:
                latest[event.local_production_id.id] = event
        current = {
            line.production_id.id: line.member_key for line in self.actual_order_ids
        }
        for member, event in latest.items():
            if (
                event.resulting == "approved"
                and current.get(member) != event.member_key
            ):
                self._insert(
                    "review.log",
                    [
                        {
                            "name": "Local MO evidence changed",
                            "actor": self.env.uid,
                            "local_production_id": member,
                            "member_key": event.member_key,
                            "previous": "approved",
                            "resulting": "draft",
                            "fingerprint": self.inputs_hash,
                            "evidence": {"superseded_event": event.id},
                        }
                    ],
                )
        super(Frozen, self.variance_ids.sudo()).unlink()
        self._insert("variance", c.lines)
        pending = c.issues.copy()
        for e in self.exception_ids:
            found = pending.pop(e.fingerprint, None)
            if not found and e.status != "resolved":
                update(
                    e,
                    status="resolved",
                    reason="Condition absent on recalculation",
                    validation="Cleared",
                    resolved_by=self.env.uid,
                    resolved_at=fields.Datetime.now(),
                )
                self._event("Exception resolved", e.reason, exception=e.id)
            elif found and (
                e.status == "resolved"
                or (e.status == "acknowledged" and e.validation != self.inputs_hash)
            ):
                update(
                    e,
                    status="reopened",
                    reason=False,
                    resolved_by=False,
                    resolved_at=False,
                    validation="Review required",
                )
                self._event("Exception reopened", exception=e.id)
        self._insert("exception", list(pending.values()))
        self._transition(
            "calculated",
            "Calculation completed",
            stale=False,
            revision_delta=self.known_cost - self.previous_id.known_cost
            if self.previous_id
            else 0,
            **c.result,
        )

    def _chain(self):
        mo = self.production_id
        if not mo:
            raise ValidationError("Original manufacturing order unavailable.")
        mo.check_access("read")
        chain = (mo.production_group_id.sudo().production_ids or mo).with_env(self.env)
        chain.check_access("read")
        chain = chain.sorted(lambda m: (m.backorder_sequence, m.id))
        if chain[0] != mo or any(
            m.company_id != self.company_id or m.product_id != self.product_id
            for m in chain
        ):
            raise ValidationError("Production group changed.")
        return chain

    def _lock_sources(self, chain):
        """Use the same source lock order for calculation and final review."""
        moves = chain.all_move_raw_ids | chain.all_move_ids
        moves |= moves.returned_move_ids
        for records in (
            chain.production_group_id,
            chain,
            chain.workorder_ids,
            chain.workorder_ids.time_ids,
            moves,
            moves.move_line_ids,
        ):
            records.sudo().lock_for_update()
        return moves

    def _check_snapshot(self, chain, lock=False):
        if lock:
            moves = self._lock_sources(chain)
            for records in (
                chain.workorder_ids.workcenter_id,
                moves.product_id,
                moves.product_id.product_tmpl_id,
                self.company_id.gt_cost_threshold_ids,
            ):
                records.sudo().lock_for_update()
        engine = Calculation(self, chain)
        values = engine.run()
        if lock:
            for model, rows in self.actual_ids.grouped("model_name").items():
                self.env[model].browse(
                    sorted(set(rows.mapped("source_key")))
                ).exists().sudo().lock_for_update()
            self.env[PREFIX + "profile"].browse(
                sorted(p.id for p in engine.profiles.values())
            ).sudo().lock_for_update()
        c, key = self._analyse(engine, values)
        return (
            key == self.inputs_hash
            and c.result["reconciled"] == self.reconciled
            and sorted(x["fingerprint"] for x in c.lines)
            == sorted(self.variance_ids.mapped("fingerprint"))
            and set(c.issues)
            == set(
                self.exception_ids.filtered(lambda e: e.status != "resolved").mapped(
                    "fingerprint"
                )
            )
            and all(self[k] == v for k, v in c.result.items() if k != "assessment")
            and all(
                self[k] == v for k, v in values.items() if isinstance(v, (int, float))
            )
        )

    def _decide(self, action, reason="", issue=None):
        roll = self._authorise(action not in ("submit", "check", "submit_member"))
        with self.env.cr.savepoint():
            roll._lock_review()
            return roll._apply(
                action,
                (reason or "").strip(),
                issue.with_env(roll.env) if issue else None,
            )

    def _apply(self, action, reason, issue):
        state = self.review_state
        allowed = {
            "local": ["calculated"],
            "reject_member": ["calculated"],
            "submit_member": ["calculated"],
            "submit": ["calculated"],
            "reject": ["pending"],
            "approve": ["pending"],
            "revise": ["approved"],
            "assign": ["calculated", "pending"],
            "acknowledge": ["calculated", "pending"],
        }
        if action != "check" and state not in allowed.get(action, []):
            raise ValidationError("Invalid review transition.")
        if (
            action
            in ("reject", "revise", "acknowledge", "approve", "local", "reject_member")
            and not reason
        ):
            raise ValidationError("Document the decision first.")
        try:
            chain = self._chain()
        except ValidationError as error:
            if action != "check":
                raise
            update(self, stale=True, freshness="Manufacturing scope unavailable")
            self._event("Stale calculation", str(error))
            return {"type": "ir.actions.client", "tag": "reload"}
        if action == "revise":
            return self._revision(reason)
        if action in ("local", "submit_member", "reject_member"):
            self._review_member(chain, issue, reason, action)
        elif action == "reject":
            self._transition("rejected", "Cost rejected", reason)
        elif action in ("assign", "acknowledge"):
            if (
                not issue
                or issue.rollup_id != self
                or issue.status not in ("open", "assigned", "reopened")
            ):
                raise ValidationError("Select an active exception on this revision.")
            update(self, decision_sequence=self.decision_sequence + 1)
            if action == "assign":
                update(issue, status="assigned", reviewer_id=self.env.uid)
                self._event("Exception assigned", exception=issue.id)
            else:
                if issue.blocking or self.stale:
                    raise ValidationError("Correct the source and recalculate.")
                update(
                    issue,
                    status="acknowledged",
                    reviewer_id=self.env.uid,
                    reason=reason,
                    resolved_by=self.env.uid,
                    resolved_at=fields.Datetime.now(),
                    validation=self.inputs_hash,
                )
                self._event("Exception acknowledged", reason, exception=issue.id)
        else:
            if not self.calculated_at:
                raise ValidationError("Calculate actual costs first.")
            try:
                fresh = self._check_snapshot(chain, action == "approve")
            except ValidationError:
                if action != "check":
                    raise
                fresh = False
            if action == "check":
                update(
                    self,
                    stale=not fresh,
                    freshness="Inputs match at last check"
                    if fresh
                    else "Source or policy divergence",
                )
                self._event("Inputs checked" if fresh else "Stale calculation")
            elif not fresh or self.stale:
                raise ValidationError(
                    "Stale calculation. Reject pending review and recalculate."
                )
            elif action == "submit":
                if not self.reconciled or self.wip or not self.has_unit:
                    raise ValidationError(
                        "Resolve scope and reconciliation before submission."
                    )
                if any(row.member_state == "pending" for row in self.actual_order_ids):
                    raise ValidationError("Decide pending member submissions first.")
                self._transition("pending", "Review submitted")
            else:
                self._approve(reason)
        return {"type": "ir.actions.client", "tag": "reload"}

    def _review_member(self, chain, order, reason, action):
        if (
            not order
            or order not in self.actual_order_ids
            or self.scope != "batch"
            or not order.member_key
        ):
            raise ValidationError("Select a calculated batch member.")
        before = order.member_state
        after = {
            "submit_member": "pending",
            "local": "approved",
            "reject_member": "rejected",
        }[action]
        if (
            before not in ("draft", "rejected")
            if after == "pending"
            else before != "pending"
        ):
            raise ValidationError("Invalid member review transition.")
        member = order.production_id
        rows = self.actual_ids.filtered(lambda x: x.production_id == member)
        if after != "rejected":
            if self.stale or not self._check_snapshot(chain, True):
                raise ValidationError("Recalculate before local review.")
            if (
                not self.complete
                or member.state != "done"
                or order.output <= 0
                or any(
                    (
                        x.issue
                        and not (x == order and x.issue == "WIP allocation unresolved")
                    )
                    or x.estimated
                    or (x.component == "operation" and x.payload["state"] != "done")
                    for x in rows
                )
            ):
                raise ValidationError(
                    "A completed member with verified sources is required."
                )
            charges = sum(
                x.amount
                for x in rows
                if x.component == "material"
                or (x.component == "overhead" and x.basis == "batch")
            )
            charges += sum(x.conversion for x in rows if x.component == "operation")
            if not self.currency_id.is_zero(charges - order.total):
                raise ValidationError("Member costs do not reconcile.")
        # Never link the permanent evidence to replaceable calculation lines.
        keys = [
            k
            for k, f in rows._fields.items()
            if f.store and k not in ("id", "cumulative")
        ]
        snapshot = rows.read(keys, load=None) if after == "approved" else []
        evidence = {
            "production": member.id,
            "output": order.output,
            "total": order.total,
            "unit_cost": order.total / order.output if order.output else None,
            "baseline": self.fingerprint,
            "scope": "member",
            "sources": rows.mapped("fingerprint"),
            "snapshot": json.loads(json.dumps(snapshot, default=str)),
        }
        update(self, decision_sequence=self.decision_sequence + 1)
        self._insert(
            "review.log",
            [
                {
                    "name": "Local MO " + after,
                    "actor": self.env.uid,
                    "reason": reason,
                    "local_production_id": member.id,
                    "member_key": order.member_key,
                    "previous": before,
                    "resulting": after,
                    "fingerprint": self.inputs_hash,
                    "evidence": evidence,
                }
            ],
        )
        order.invalidate_recordset(["member_state"])

    def _approve(self, reason):
        active = self.exception_ids.filtered(lambda e: e.status != "resolved")
        if (
            not self.reconciled
            or not self.complete
            or not self.has_unit
            or self.completed <= 0
            or self.wip
            or self.unresolved
            or self.quality not in ("verified", "estimated")
            or any(
                e.blocking
                or e.status != "acknowledged"
                or e.validation != self.inputs_hash
                for e in active
            )
            or (
                self.has_estimates
                and not any(e.category.startswith("Estimated ") for e in active)
            )
            or not self.currency_id.is_zero(
                sum(self.variance_ids.mapped("difference")) - self.variance
            )
        ):
            raise ValidationError(
                "Resolve blocking issues and acknowledge permitted exceptions."
            )
        if self.previous_id:
            if not self.previous_id.effective or self.previous_id.scope != self.scope:
                raise ValidationError("Previous approval scope changed.")
            update(self.previous_id, effective=False)
            self.previous_id.flush_recordset(["effective"])
        self._transition(
            "approved",
            "Revision approved" if self.previous_id else "Cost approved",
            reason,
            approved_by=self.env.uid,
            approved_at=fields.Datetime.now(),
            effective=True,
            classification="Approved Management Estimate"
            if self.has_estimates
            else "Approved Verified Actual",
        )
        self._event("Effective snapshot changed", reason, prior=self.previous_id.id)

    def _revision(self, reason):
        if self.currency_id != self.company_id.currency_id:
            raise ValidationError("Cannot revise a baseline in a different company currency.")
        if not self.effective or self.search_count([("previous_id", "=", self.id)]):
            raise ValidationError("Use the latest revision.")
        root = self.parent_id or self
        keys = [
            "name",
            "production_id",
            "production_key",
            "product_id",
            "bom_id",
            "quantity",
            "uom_id",
            "captured",
            "origin",
            "complete",
            "fingerprint",
            "state",
            "unit_cost",
            "materials",
            "operations",
            "issue",
            "amount",
            "planned_batch",
            "output_factor",
        ]
        data = {
            k: root[k].id if root._fields[k].type == "many2one" else root[k]
            for k in keys
        }
        new = self.sudo()._freeze(
            dict(
                data,
                kind="revision",
                parent_id=root.id,
                previous_id=self.id,
                revision=self.revision + 1,
            )
        )
        for children in (root.operation_ids, root.material_ids, root.source_ids):
            if children:
                super(Frozen, children.sudo().browse()).create(
                    children.copy_data({"rollup_id": new.id})
                )
        self._event("Revision authorized", reason, new_revision=new.id)
        new.with_env(self.env)._event("Revision created", reason, prior=self.id)
        return {
            "type": "ir.actions.act_window",
            "name": "Cost revision",
            "res_model": self._name,
            "res_id": new.id,
            "views": [(False, "form")],
        }

    def _dialog(self, action, issue=None):
        self._authorise()
        return {
            "type": "ir.actions.act_window",
            "name": "Document decision",
            "res_model": PREFIX + "decision",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_rollup_id": self.id,
                "default_decision": action,
                "default_exception_id": issue.id if issue else False,
            },
        }

    def action_submit(self):
        return self._decide("submit")

    def action_check(self):
        return self._decide("check")

    def action_approve(self):
        return self._dialog("approve")

    def action_reject(self):
        return self._dialog("reject")

    def action_revise(self):
        return self._dialog("revise")

    def action_history(self):
        self._authorise(False)
        return {
            "type": "ir.actions.act_window",
            "name": "Revisions",
            "res_model": self._name,
            "views": [(False, "list"), (False, "form")],
            "domain": [("production_key", "=", self.production_key)],
        }
