// الزجاجة تتبع الماوس داخل العقد
if (matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)").matches) {
  document.querySelectorAll(".niche").forEach(function (el) {
    el.addEventListener("pointermove", function (e) {
      var r = el.getBoundingClientRect();
      el.style.setProperty("--x", ((e.clientX - r.left) / r.width * 2 - 1).toFixed(2));
      el.style.setProperty("--y", ((e.clientY - r.top) / r.height * 2 - 1).toFixed(2));
    });
    el.addEventListener("pointerleave", function () {
      el.style.removeProperty("--x");
      el.style.removeProperty("--y");
    });
  });
}
