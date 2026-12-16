"use strict";

importScripts(
  "../assets/d3/d3-quadtree.min.js",
  "../assets/d3/d3-dispatch.min.js",
  "../assets/d3/d3-timer.min.js",
  "../assets/d3/d3-force.min.js"
);

self.onmessage = function (event) {
  try {
    const data = event.data || {};
    const nodes = Array.isArray(data.nodes) ? data.nodes : [];
    const links = Array.isArray(data.links) ? data.links : [];
    const d3lib = self.d3;
    if (!d3lib || typeof d3lib.forceSimulation !== "function") {
      throw new Error("d3_force_unavailable");
    }
    const simulation = d3lib.forceSimulation(nodes)
      .force("link", d3lib.forceLink(links).id(function (node) { return node.id; })
        .distance(function (link) {
          return 34 + 24 / Math.sqrt(Math.max(1, Number(link.weight) || 1));
        })
        .strength(function (link) {
          return Math.min(0.22, 0.025 + (Number(link.weight) || 1) * 0.012);
        }))
      .force("charge", d3lib.forceManyBody().strength(-26).distanceMax(360))
      .force("center", d3lib.forceCenter(0, 0))
      .force("x", d3lib.forceX(0).strength(0.035))
      .force("y", d3lib.forceY(0).strength(0.035))
      .alphaDecay(0.08)
      .stop();
    simulation.tick(80);
    self.postMessage({
      ok: true,
      positions: nodes.map(function (node) {
        return { id: node.id, x: node.x, y: node.y };
      })
    });
  } catch (error) {
    self.postMessage({ ok: false, error: String((error && error.message) || error) });
  }
};
