(function () {
  "use strict";

  const rows = document.getElementById("report-rows");
  const lineage = document.getElementById("report-lineage");
  const revisionPanel = document.getElementById("report-diff");
  const rollbackVersion = document.getElementById("rollback-version");
  let selectedReport = null;

  function shortId(value) {
    return String(value || "").slice(0, 8);
  }

  // M36: a report must stay explainable after the source data moved on, so the
  // snapshot summary (row/column counts, numeric ranges, cardinality) is shown
  // above the raw JSON. Legacy snapshots have no summary — say so instead of
  // rendering an empty list.
  function snapshotLine(snapshot) {
    const summary = (snapshot && snapshot.summary) || {};
    const head = "快照 " + shortId(snapshot.id) + " · " + RF.formatTime(snapshot.executed_at);
    if (summary.row_count === undefined) {
      return head + " · 无摘要（历史快照）";
    }
    const columns = summary.columns || [];
    const numbers = columns
      .filter(function (item) { return item.kind === "numeric"; })
      .slice(0, 3)
      .map(function (item) {
        return item.name + " " + item.min + "~" + item.max + "（均值 " + item.mean + "）";
      });
    const labels = columns
      .filter(function (item) { return item.kind === "other"; })
      .slice(0, 3)
      .map(function (item) { return item.name + " " + item.distinct + " 个不同值"; });
    const detail = numbers.concat(labels);
    return head + " · " + summary.row_count + " 行 · " + summary.column_count + " 列" +
      (summary.truncated ? "（列已截断）" : "") +
      (detail.length ? "\n    " + detail.join("；") : "");
  }

  async function showLineage(report) {
    const snapshots = (report.lineage && report.lineage.snapshots) || [];
    const lines = ["数据快照（" + snapshots.length + "）："];
    if (snapshots.length) {
      snapshots.forEach(function (snapshot) { lines.push("  " + snapshotLine(snapshot)); });
    } else {
      lines.push("  这份报告没有引用数据集快照。");
    }
    lines.push("", "原始 lineage JSON：");
    lineage.textContent = lines.join("\n") + "\n" + JSON.stringify(report.lineage, null, 2);
  }

  function revisionLines(report, revisions) {
    const lines = revisions.map(function (item) {
      const marker = item.id === report.id ? "  ← 当前" : "";
      const rolledBack = item.rolled_back_from ? " · 回滚自 v" + item.rolled_back_from : "";
      return "v" + item.version + " · " + item.title + " · " +
        RF.formatTime(item.created_at) + rolledBack + marker;
    });
    return ["版本链：", ...lines].join("\n");
  }

  function diffLines(diff) {
    if (diff.identical) {
      return ["", "与上一版无差异。"];
    }
    const lines = ["", "与 v" + diff.base_version + " 对比："];
    if (diff.title_before !== null) {
      lines.push("标题：" + diff.title_before + " → " + diff.title_after);
    }
    if (diff.summary_before !== null) {
      lines.push("摘要已修改。");
    }
    diff.sections_added.forEach(function (id) { lines.push("新增章节：" + id); });
    diff.sections_removed.forEach(function (id) { lines.push("删除章节：" + id); });
    diff.kpis.forEach(function (item) {
      lines.push("KPI " + item.label + "：" + item.before + " → " + item.after);
    });
    diff.charts.forEach(function (item) {
      lines.push("图表 " + item.title + "：series " + item.series_before + "→" +
        item.series_after + "，点数 " + item.points_before + "→" + item.points_after);
    });
    diff.tables.forEach(function (item) {
      lines.push("表格 " + item.title + "：行数 " + item.rows_before + "→" + item.rows_after);
    });
    diff.comparisons.forEach(function (item) {
      const changed = item.changed.length ? "，变化指标：" + item.changed.join("、") : "";
      lines.push("对比 " + item.title + "：行数 " + item.rows_before + "→" + item.rows_after + changed);
    });
    diff.texts.forEach(function (item) {
      lines.push("文本（" + item.section + "）已修改。");
    });
    return lines;
  }

  async function showRevisions(report) {
    selectedReport = report;
    revisionPanel.textContent = "加载版本链…";
    try {
      const revisions = await RF.get("/reports/" + report.id + "/revisions");
      const lines = revisionLines(report, revisions);
      if (report.parent_report_id) {
        const diff = await RF.get("/reports/" + report.id + "/diff");
        lines.push(...diffLines(diff));
      } else {
        lines.push("", "首个版本，没有可对比的上一版。");
      }
      revisionPanel.textContent = lines.join("\n");
    } catch (error) {
      revisionPanel.textContent = "读取版本失败：" + error.message;
    }
  }

  async function rollback() {
    if (!selectedReport) {
      RF.toast("先选择一份报告", "error");
      return;
    }
    const version = Number(rollbackVersion.value);
    if (!version || version < 1) {
      RF.toast("请输入要回滚的版本号", "error");
      return;
    }
    try {
      const created = await RF.post("/reports/" + selectedReport.id + "/rollback", {
        version: version
      });
      RF.toast("已回滚为 v" + created.version);
      rollbackVersion.value = "";
      load();
    } catch (error) {
      RF.toast("回滚失败：" + error.message, "error");
    }
  }

  function renderRow(report) {
    const row = document.createElement("tr");
    row.appendChild(RF.el("td", report.title));
    row.appendChild(RF.el("td", "v" + (report.version || 1)));
    row.appendChild(RF.el("td", report.status));
    row.appendChild(RF.el("td", report.renderer || "—"));
    const snapshots = (report.lineage && report.lineage.snapshot_ids) || [];
    row.appendChild(RF.el("td", String(snapshots.length)));
    row.appendChild(RF.el("td", RF.formatTime(report.created_at)));

    const actions = document.createElement("td");
    const versions = RF.el("button", "版本", "btn");
    versions.addEventListener("click", function () {
      showRevisions(report);
    });
    const view = RF.el("button", "Lineage", "btn");
    view.addEventListener("click", function () {
      showLineage(report);
    });
    const open = RF.el("a", "打开", "btn");
    open.href = "/api/v1/reports/" + report.id + "/download";
    open.target = "_blank";
    open.rel = "noopener";
    const pdf = RF.el("a", "PDF", "btn");
    pdf.href = "/api/v1/reports/" + report.id + "/pdf";
    pdf.target = "_blank";
    pdf.rel = "noopener";
    actions.appendChild(versions);
    actions.appendChild(document.createTextNode(" "));
    actions.appendChild(view);
    actions.appendChild(document.createTextNode(" "));
    actions.appendChild(open);
    actions.appendChild(document.createTextNode(" "));
    actions.appendChild(pdf);
    row.appendChild(actions);
    return row;
  }

  async function load() {
    try {
      const params = new URLSearchParams({ limit: "50" });
      const query = document.getElementById("report-search").value.trim();
      const status = document.getElementById("report-status").value;
      if (query) { params.set("q", query); }
      if (status) { params.set("status", status); }
      const reports = await RF.get("/reports?" + params.toString());
      RF.clear(rows);
      if (!reports.length) {
        const row = document.createElement("tr");
        const cell = RF.el("td", "还没有报告。", "meta");
        cell.colSpan = 7;
        row.appendChild(cell);
        rows.appendChild(row);
        return;
      }
      reports.forEach(function (report) {
        rows.appendChild(renderRow(report));
      });
    } catch (error) {
      RF.toast("加载报告失败：" + error.message, "error");
    }
  }

  document.getElementById("refresh").addEventListener("click", load);
  document.getElementById("report-status").addEventListener("change", load);
  document.getElementById("report-search").addEventListener("keydown", function (event) {
    if (event.key === "Enter") { load(); }
  });
  document.getElementById("rollback-run").addEventListener("click", rollback);
  load();
})();
