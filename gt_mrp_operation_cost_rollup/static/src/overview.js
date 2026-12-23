import { Component, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { today } from "@web/core/l10n/dates";
import { formatMonetary, formatFloat } from "@web/views/fields/formatters";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

class CostOverview extends Component {
    static template = "gt_mrp_operation_cost_rollup.Overview";
    props = useProps(standardActionServiceProps);
    serial = 0;
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.s = proxy({ busy: true, error: false, data: null, stamp: "", filters: {} });
        this.reset();
    }
    reset() {
        this.s.filters = { scope: "canonical", quality: "verified", period: "month" };
        this.period("month");
    }
    period(period) {
        const f = this.s.filters;
        f.period = period;
        if (period !== "custom") {
            const d = period === "last" ? today().minus({months: 1}) : today();
            const unit = period === "last" ? "month" : period;
            f.start = d.startOf(unit).toISODate();
            f.end = d.endOf(unit).toISODate();
        }
        this.load();
    }
    change(key, value) {
        const f = this.s.filters;
        if (key === "company") {
            delete f.product;
        }
        if (key !== "center") {
            delete f.center;
        }
        if (["company","center","product"].includes(key)) {
            if (value) {
                f[key] = Number(value);
            } else {
                delete f[key];
            }
        } else {
            f[key] = value;
        }
        this.load();
    }
    async load() {
        const request = ++this.serial;
        this.s.busy = true;
        this.s.error = false;
        const { period, ...filters } = this.s.filters;
        try {
            const data = await this.orm.call("gt.mrp.cost.rollup", "cost_overview", [filters]);
            if (request === this.serial) {
                this.s.data = data;
                this.s.filters.company = data.company;
                this.s.stamp = new Date().toLocaleTimeString();
            }
        } catch {
            if (request === this.serial) {
                this.s.error = true;
            }
        } finally {
            if (request === this.serial) {
                this.s.busy = false;
            }
        }
    }
    money(n) {
        return n == null ? "N/A" : formatMonetary(n, { currencyId: this.s.data.currency });
    }
    number(n) {
        return n == null ? "N/A" : formatFloat(n, { digits: [16, 2] });
    }
    pct(n) {
        return n == null ? "N/A" : this.number(n) + "%";
    }
    get cards() {
        const d = this.s.data;
        const f = d.financial;
        return [
            ["Comparable estimate", this.money(f.plan), f],
            [this.s.filters.quality === "verified" ? "Actual manufacturing cost" : "Management estimate", this.money(f.actual), f],
            ["Net variance", this.money(f.net), f, f.net],
            ["Weighted variance", this.pct(f.percent), f, f.net],
            ["Original estimate", this.money(f.original), f],
            ["Gross unfavorable", this.money(f.plus), d.positive, f.plus],
            ["Gross favorable", this.money(f.minus), d.negative, f.minus],
            ["Approved scopes", f.ids.length, f],
        ];
    }
    get charts() {
        const d = this.s.data;
        return [["Production trend", d.trend, d.financial], ["Cost composition", d.composition, d.financial],
            ["Variance drivers", d.drivers, d.allLines], ["Operations · top 8 by net conversion variance", d.operations.slice(0,8), d.allOps]];
    }
    bar(rows, value) {
        const max = Math.max(1,...rows.map(r => Math.max(Math.abs(r.value || 0),Math.abs(r.actual || 0),Math.abs(r.plan || 0))));
        return "width:" + Math.abs(value) * 100 / max + "%";
    }
    open(row, mode = "list") {
        const types = ["list", "form"];
        if (row.model !== "gt.mrp.cost.exception") {
            types.push("pivot","graph");
        }
        const views = [mode,...types.filter(t => t !== mode)].map(t => [false,t]);
        return this.action.doAction({ type: "ir.actions.act_window", name: row.label,
            res_model: row.model, views, domain: [["id","in",[...row.ids]]],
            res_id: mode === "form" ? row.ids[0] : false });
    }
}
registry.category("actions").add("gt_cost_overview", CostOverview);
