(function () {
  "use strict";
  var gallery = document.querySelector(".demo-gallery");
  if (!gallery) return;
  var links = Array.from(gallery.querySelectorAll("aside nav a"));
  var projects = links.map(function (link) { return document.getElementById(link.hash.slice(1)); });
  var active = -1;

  function track() {
    var target = Math.min(window.innerHeight * 0.39, 330);
    var bottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 3;
    var index = bottom ? projects.length - 1 : 0;
    projects.forEach(function (project, i) {
      var top = project.getBoundingClientRect().top;
      // Near the end two anchors can share the same maximum scroll position.
      if (bottom ? links[i].hash === location.hash && top >= 70 : top <= target) index = i;
    });
    if (index === active) return;
    if (active >= 0) links[active].removeAttribute("aria-current");
    links[index].setAttribute("aria-current", "location");
    active = index;
  }

  window.addEventListener("scroll", track, { passive: true });
  window.addEventListener("resize", track);
  window.addEventListener("hashchange", track);
  gallery.addEventListener("toggle", track, true);
  track();
})();
