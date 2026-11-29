/*
 * Course runtime bridge: cmi5 (xAPI) with SCORM 1.2 fallback.
 * No external requests except the LMS-provided LRS endpoint.
 */
(function () {
  "use strict";

  var XAPI_VERSION = "1.0.3";
  var VERB_BASE = "http://adlnet.gov/expapi/verbs/";
  var CMI5_NS = "https://w3id.org/xapi/cmi5";

  function uuid() {
    if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
      var r = (Math.random() * 16) | 0;
      var v = c === "x" ? r : (r & 0x3) | 0x8;
      return v.toString(16);
    });
  }

  function isoDuration(seconds) {
    var s = Math.max(0, Math.round(seconds));
    return "PT" + s + "S";
  }

  function query(name) {
    try {
      return new URLSearchParams(window.location.search).get(name);
    } catch (e) {
      return null;
    }
  }

  function parseActor(raw) {
    if (raw) {
      try {
        var decoded = decodeURIComponent(raw);
        var parsed = JSON.parse(decoded);
        if (parsed && parsed.objectType === "Agent") return parsed;
      } catch (e) {
        /* fall through */
      }
    }
    return {
      objectType: "Agent",
      account: { homePage: "urn:cmi5:anonymous", name: "anonymous" }
    };
  }

  function findScormApi(win) {
    var guard = 0;
    var current = win;
    while (current && guard < 20) {
      try {
        if (current.API) return current.API;
        if (current.parent && current.parent !== current) {
          current = current.parent;
        } else if (current.opener) {
          current = current.opener;
        } else {
          break;
        }
      } catch (e) {
        break;
      }
      guard += 1;
    }
    if (typeof window.API !== "undefined") return window.API;
    return null;
  }

  function createScorm() {
    var api = findScormApi(window);
    if (!api) return null;
    var started = false;
    var finished = false;
    var startAt = Date.now();

    function call(name, args) {
      try {
        if (typeof api[name] === "function") return api[name].apply(api, args || []);
      } catch (e) {
        console.warn("SCORM " + name + " failed", e);
      }
      return null;
    }

    function set(key, value) {
      try {
        if (typeof api.LMSSetValue === "function") {
          api.LMSSetValue(key, String(value));
        }
      } catch (e) {
        console.warn("SCORM LMSSetValue failed", key, e);
      }
    }

    return {
      mode: "scorm",
      init: function () {
        if (started) return;
        started = true;
        try {
          if (typeof api.LMSInitialize === "function") api.LMSInitialize("");
        } catch (e) {
          console.warn("SCORM LMSInitialize failed", e);
        }
        set("cmi.core.lesson_status", "incomplete");
        set("cmi.core.score.min", 0);
        set("cmi.core.score.max", 100);
        if (typeof api.LMSCommit === "function") api.LMSCommit("");
      },
      slide: function (index) {
        set("cmi.core.lesson_location", String(index));
        if (typeof api.LMSCommit === "function") api.LMSCommit("");
      },
      complete: function (result) {
        var raw = Math.round(result.score * 100);
        set("cmi.core.score.raw", raw);
        set("cmi.core.lesson_status", result.passed ? "passed" : "failed");
        if (typeof api.LMSCommit === "function") api.LMSCommit("");
      },
      terminate: function () {
        if (!started || finished) return;
        finished = true;
        var elapsed = Math.max(1, Math.round((Date.now() - startAt) / 1000));
        var h = Math.floor(elapsed / 3600);
        var m = Math.floor((elapsed % 3600) / 60);
        var s = elapsed % 60;
        set(
          "cmi.core.session_time",
          (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s
        );
        if (typeof api.LMSCommit === "function") api.LMSCommit("");
        try {
          if (typeof api.LMSFinish === "function") api.LMSFinish("");
        } catch (e) {
          console.warn("SCORM LMSFinish failed", e);
        }
      }
    };
  }

  function createCmi5(config) {
    var endpoint = query("endpoint");
    var fetchUrl = query("fetch");
    var registration = query("registration") || uuid();
    var launchActor = query("actor");
    var activityId = query("activityId") || config.auId;
    var actor = parseActor(launchActor);
    var token = null;
    var sessionStartAt = Date.now();
    var slideStartAt = sessionStartAt;
    var queue = Promise.resolve();
    var initialized = false;
    var terminated = false;
    var debug = query("debug") === "1";

    function log() {
      if (debug) console.info.apply(console, ["[cmi5]"].concat(Array.prototype.slice.call(arguments)));
    }

    log("launch", {
      endpoint: endpoint,
      hasFetch: !!fetchUrl,
      activityId: activityId,
      registration: registration
    });
    log("launch endpoint=" + String(endpoint) + " fetch=" + String(fetchUrl));

    function auth() {
      if (!fetchUrl) return Promise.resolve(null);
      log("fetching auth token", fetchUrl);
      return fetch(fetchUrl, {
        method: "GET",
        headers: { Accept: "application/json" },
        credentials: "omit"
      })
        .then(function (response) {
          if (!response.ok) return null;
          return response.json();
        })
        .then(function (payload) {
          if (!payload) return null;
          token = payload["auth-token"] || payload.token || null;
          log("auth token", token ? "received" : "missing");
          return token;
        })
        .catch(function (error) {
          log("auth failed", String(error));
          return null;
        });
    }

    function statementsUrl() {
      var base = String(endpoint || "").replace(/\/+$/, "");
      if (!base) return null;
      if (/\/statements$/.test(base)) return base;
      return base + "/statements";
    }

    function post(statement) {
      var url = statementsUrl();
      log("statementsUrl", String(url));
      if (!url) return Promise.resolve();
      log("POST", url, statement.verb.id);
      var headers = {
        "Content-Type": "application/json",
        "X-Experience-API-Version": XAPI_VERSION
      };
      if (token) headers.Authorization = token;
      return fetch(url, {
        method: "POST",
        headers: headers,
        body: JSON.stringify(statement),
        keepalive: true,
        credentials: "omit"
      })
        .then(function (response) {
          log("POST result", response.status);
          return response;
        })
        .catch(function (error) {
          console.warn("xAPI statement failed", error);
          log("POST failed", String(error));
        });
    }

    function send(verb, extra) {
      log("queue", verb);
      var statement = {
        actor: actor,
        verb: {
          id: VERB_BASE + verb,
          display: { "en-US": verb }
        },
        object: { objectType: "Activity", id: activityId },
        context: {
          registration: registration,
          contextActivities: {
            grouping: [{ objectType: "Activity", id: config.courseId }]
          }
        },
        timestamp: new Date().toISOString()
      };
      if (extra) {
        Object.keys(extra).forEach(function (key) {
          statement[key] = extra[key];
        });
      }
      queue = queue.then(function () {
        return post(statement);
      });
      return queue;
    }

    return {
      mode: "cmi5",
      init: function () {
        if (initialized) return;
        initialized = true;
        queue = auth().then(function (value) {
          token = value;
        });
        send("initialized");
      },
      slide: function (index, title) {
        var elapsed = Math.max(1, Math.round((Date.now() - slideStartAt) / 1000));
        slideStartAt = Date.now();
        send("experienced", {
          result: { duration: isoDuration(elapsed) },
          context: {
            registration: registration,
            contextActivities: {
              grouping: [{ objectType: "Activity", id: config.courseId }]
            },
            extensions: {
              [CMI5_NS + "/context/extensions/sessionid"]: registration
            }
          }
        });
        if (title) {
          console.info("Slide " + (index + 1) + ": " + title);
        }
      },
      complete: function (result) {
        var scaled = Math.max(0, Math.min(1, result.score));
        var score = {
          scaled: scaled,
          raw: Math.round(scaled * 100),
          min: 0,
          max: 100
        };
        send("completed", { result: { completion: true, duration: isoDuration((Date.now() - sessionStartAt) / 1000) } });
        send(result.passed ? "passed" : "failed", {
          result: { success: !!result.passed, completion: true, score: score }
        });
      },
      terminate: function () {
        if (!initialized || terminated) return;
        terminated = true;
        send("terminated");
      }
    };
  }

  function createPreview() {
    return {
      mode: "preview",
      init: function () {
        console.info("Course runtime: preview mode (no LMS detected).");
      },
      slide: function () {},
      complete: function (result) {
        console.info("Course completed in preview mode", result);
      },
      terminate: function () {}
    };
  }

  function init(config) {
    var cmi5 = query("endpoint") || query("fetch");
    var runtime;
    if (cmi5) {
      runtime = createCmi5(config);
    } else {
      runtime = createScorm();
      if (!runtime) runtime = createPreview();
    }

    runtime.init();

    window.addEventListener("pagehide", function () {
      runtime.terminate();
    });

    return runtime;
  }

  window.CourseRuntime = { init: init };
})();
