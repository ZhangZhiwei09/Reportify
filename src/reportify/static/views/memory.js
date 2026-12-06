(function () {
  "use strict";

  const list = document.getElementById("memory-list");
  const form = document.getElementById("memory-form");
  const searchForm = document.getElementById("memory-search-form");
  const searchResults = document.getElementById("memory-search-results");

  const KIND_LABELS = {
    fact: "事实",
    preference: "偏好",
    definition: "口径定义"
  };

  function kindLabel(kind) {
    return KIND_LABELS[kind] || kind;
  }

  function metaLine(item) {
    const parts = [kindLabel(item.kind), item.scope];
    if (item.tags && item.tags.length) {
      parts.push(item.tags.join("、"));
    }
    parts.push(RF.formatTime(item.created_at));
    return parts.join(" · ");
  }

  async function remove(item) {
    try {
      await RF.del("/memory/" + item.id);
      RF.toast("已删除记忆");
      load();
    } catch (error) {
      RF.toast("删除失败：" + error.message, "error");
    }
  }

  function renderMemory(item) {
    const row = RF.el("li", undefined, "list-item");
    const body = RF.el("span");
    body.appendChild(RF.el("span", item.content));
    body.appendChild(RF.el("span", metaLine(item), "meta"));
    row.appendChild(body);

    const button = RF.el("button", "删除", "btn danger");
    button.addEventListener("click", function (event) {
      event.stopPropagation();
      remove(item);
    });
    row.appendChild(button);
    return row;
  }

  async function load() {
    try {
      const items = await RF.get("/memory?limit=100");
      RF.clear(list);
      if (!items.length) {
        list.appendChild(RF.el("li", "还没有记忆。", "list-item meta"));
        return;
      }
      items.forEach(function (item) {
        list.appendChild(renderMemory(item));
      });
    } catch (error) {
      RF.toast("加载记忆失败：" + error.message, "error");
    }
  }

  function renderSearchResult(item) {
    const row = RF.el("li", undefined, "list-item");
    row.appendChild(RF.el("span", item.content));
    row.appendChild(RF.el("span", kindLabel(item.kind) + " · " + RF.shortId(item.id), "meta"));
    return row;
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    const data = new FormData(form);
    const content = String(data.get("content") || "").trim();
    if (!content) {
      return;
    }
    try {
      await RF.post("/memory", {
        content: content,
        kind: String(data.get("kind") || "fact"),
        scope: "global"
      });
      form.reset();
      RF.toast("记忆已保存");
      load();
    } catch (error) {
      RF.toast("保存失败：" + error.message, "error");
    }
  });

  searchForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    const data = new FormData(searchForm);
    const query = String(data.get("q") || "").trim();
    if (!query) {
      return;
    }
    try {
      const items = await RF.get(
        "/memory/search?q=" + encodeURIComponent(query) + "&limit=10"
      );
      RF.clear(searchResults);
      if (!items.length) {
        searchResults.appendChild(RF.el("li", "没有命中。", "list-item meta"));
        return;
      }
      items.forEach(function (item) {
        searchResults.appendChild(renderSearchResult(item));
      });
    } catch (error) {
      RF.toast("检索失败：" + error.message, "error");
    }
  });

  document.getElementById("refresh").addEventListener("click", load);
  load();
})();
