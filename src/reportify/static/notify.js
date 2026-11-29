/* Unread notifications badge for every console page (M12). */
(function () {
  "use strict";

  const host = document.getElementById("notify");
  if (!host) {
    return;
  }

  let panel = null;
  let timer = null;

  function closePanel() {
    if (panel) {
      panel.remove();
      panel = null;
    }
  }

  function renderItem(item) {
    const row = RF.el("div", null, "notify-item");
    row.appendChild(RF.badge(item.level === "error" ? "错误" : item.level === "warning" ? "提醒" : "信息",
      item.level === "error" ? "badge danger" : item.level === "warning" ? "badge" : "badge muted"));
    row.appendChild(RF.el("strong", item.title));
    const meta = RF.el("span", RF.formatTime(item.created_at), "meta");
    row.appendChild(meta);
    return row;
  }

  function openPanel() {
    closePanel();
    panel = document.createElement("div");
    panel.className = "notify-panel";
    const head = RF.el("div", null, "notify-head");
    head.appendChild(RF.el("span", "最近通知"));
    const readAll = RF.el("button", "全部已读", "btn");
    readAll.type = "button";
    readAll.addEventListener("click", function () {
      RF.post("/notifications/read-all")
        .then(function () {
          closePanel();
          refresh();
        })
        .catch(function (error) {
          RF.toast(error.message, "error");
        });
    });
    head.appendChild(readAll);
    panel.appendChild(head);

    const body = RF.el("div", null, "notify-body");
    body.appendChild(RF.el("p", "加载中…", "meta"));
    panel.appendChild(body);
    host.appendChild(panel);

    RF.get("/notifications?limit=10")
      .then(function (items) {
        RF.clear(body);
        if (!items.length) {
          body.appendChild(RF.el("p", "没有未读通知。", "meta"));
          return;
        }
        items.forEach(function (item) {
          body.appendChild(renderItem(item));
        });
      })
      .catch(function (error) {
        body.appendChild(RF.el("p", "读取失败：" + error.message, "meta"));
      });
  }

  function paint(count) {
    RF.clear(host);
    const button = RF.el("button", count > 0 ? "通知 " + count : "通知", "notify-button");
    button.type = "button";
    button.addEventListener("click", function () {
      if (panel) {
        closePanel();
      } else {
        openPanel();
      }
    });
    host.appendChild(button);
  }

  function refresh() {
    RF.get("/notifications/unread-count")
      .then(function (payload) {
        paint(payload.unread || 0);
      })
      .catch(function () {
        paint(0);
      });
  }

  function schedule() {
    if (timer) {
      window.clearInterval(timer);
    }
    timer = window.setInterval(function () {
      if (!document.hidden) {
        refresh();
      }
    }, 30000);
  }

  refresh();
  schedule();
})();
