/* Accessible, local-only horizontal resize for the workspace assistant panel. */
(function () {
  var STORAGE_KEY = "devmentor.ai.assistant.width";
  var MIN_ASSISTANT = 280;
  var MIN_EDITOR = 340;
  var DEFAULT_WIDTH = 320;
  var dragging = false;

  function row() { return document.querySelector(".editor-chat-row"); }
  function panel() { return document.querySelector(".ai-chat-panel"); }
  function handle() { return document.getElementById("assistant-resize-handle"); }

  function limits() {
    var root = row(), side = document.querySelector(".sidebar-panel");
    if (!root) return {min: MIN_ASSISTANT, max: 380};
    var sideWidth = side && getComputedStyle(side).position !== "fixed" ? side.getBoundingClientRect().width : 0;
    var available = Math.max(0, root.getBoundingClientRect().width - sideWidth - 8);
    return {min: Math.min(MIN_ASSISTANT, Math.max(120, available - 180)),
      max: Math.max(MIN_ASSISTANT, Math.min(Math.floor(available * 0.60), available - MIN_EDITOR))};
  }

  function setWidth(value, persist) {
    var root = row(), target = panel(), divider = handle();
    if (!root || !target) return;
    var range = limits();
    var width = Math.max(range.min, Math.min(range.max, Math.round(value)));
    root.style.setProperty("--devmentor-ai-width", width + "px");
    if (divider) {
      divider.setAttribute("aria-valuenow", String(width));
      divider.setAttribute("aria-valuemin", String(range.min));
      divider.setAttribute("aria-valuemax", String(range.max));
    }
    if (persist) localStorage.setItem(STORAGE_KEY, String(width));
  }

  function maximize() {
    var range = limits(); setWidth(range.max, true);
  }
  function reset() { setWidth(DEFAULT_WIDTH, true); }
  function onDown(event) {
    dragging = true;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp, {once: true});
    event.preventDefault();
  }
  function onMove(event) {
    if (!dragging) return;
    var root = row(); if (!root) return;
    var rect = root.getBoundingClientRect();
    setWidth(rect.right - event.clientX, false);
  }
  function onUp() {
    dragging = false;
    document.body.style.cursor = ""; document.body.style.userSelect = "";
    document.removeEventListener("pointermove", onMove);
    var root = row();
    if (root) localStorage.setItem(STORAGE_KEY, getComputedStyle(root).getPropertyValue("--devmentor-ai-width").trim().replace("px", ""));
  }
  function onKey(event) {
    var current = parseInt(localStorage.getItem(STORAGE_KEY), 10) || DEFAULT_WIDTH;
    if (event.key === "ArrowLeft") setWidth(current + 20, true);
    else if (event.key === "ArrowRight") setWidth(current - 20, true);
    else if (event.key === "Home") reset();
    else if (event.key === "End") maximize();
    else return;
    event.preventDefault();
  }
  function init() {
    var divider = handle();
    if (!divider || divider._assistantResizeReady) return;
    divider._assistantResizeReady = true;
    divider.addEventListener("pointerdown", onDown);
    divider.addEventListener("keydown", onKey);
    var saved = parseInt(localStorage.getItem(STORAGE_KEY), 10);
    setWidth(Number.isFinite(saved) ? saved : DEFAULT_WIDTH, false);
  }
  window.devmentorAssistantLayout = function (action) {
    if (action === "maximize") maximize();
    else if (action === "reset") reset();
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  new MutationObserver(init).observe(document.documentElement, {childList: true, subtree: true});
  window.addEventListener("resize", function () {
    var saved = parseInt(localStorage.getItem(STORAGE_KEY), 10) || DEFAULT_WIDTH;
    setWidth(saved, false);
  });
})();
