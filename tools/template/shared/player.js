(function () {
  "use strict";

  var dataNode = document.getElementById("course-data");
  if (!dataNode) return;

  var data = JSON.parse(dataNode.textContent);
  var course = data.course || {};
  var au = data.au || {};
  var slides = Array.isArray(au.slides) ? au.slides : [];
  var mastery = typeof au.masteryScore === "number" ? au.masteryScore : 0.7;

  var state = {
    index: 0,
    quiz: {},
    completed: false
  };

  var els = {
    slide: document.getElementById("slide"),
    toc: document.getElementById("toc"),
    tocMobile: document.getElementById("toc-mobile"),
    prev: document.getElementById("prev"),
    next: document.getElementById("next"),
    counter: document.getElementById("counter"),
    progress: document.getElementById("progress-bar"),
    progressWrap: document.querySelector(".progress"),
    toast: document.getElementById("toast"),
    mobileToc: document.querySelector(".mobile-toc")
  };

  var runtime =
    window.CourseRuntime && window.CourseRuntime.init
      ? window.CourseRuntime.init({
          courseId: course.cmi5CourseId || course.slug || "urn:course",
          auId: au.cmi5AuId || au.id || "urn:course:au:1",
          courseTitle: course.title || "",
          auTitle: au.title || "",
          masteryScore: mastery
        })
      : null;

  var toastTimer = null;

  function toast(message) {
    if (!els.toast) return;
    els.toast.textContent = message;
    els.toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      els.toast.classList.remove("is-visible");
    }, 2600);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function sanitize(html) {
    var template = document.createElement("template");
    template.innerHTML = html || "";
    var blocked = template.content.querySelectorAll(
      "script,style,iframe,object,embed,link,meta,form,base"
    );
    Array.prototype.forEach.call(blocked, function (node) {
      node.parentNode.removeChild(node);
    });
    var all = template.content.querySelectorAll("*");
    Array.prototype.forEach.call(all, function (node) {
      Array.prototype.slice.call(node.attributes || []).forEach(function (attr) {
        if (/^on/i.test(attr.name)) node.removeAttribute(attr.name);
        if (/^(href|src|xlink:href)$/i.test(attr.name) && /^\s*javascript:/i.test(attr.value)) {
          node.removeAttribute(attr.name);
        }
      });
    });
    return template.content;
  }

  function prose(html) {
    var wrapper = el("div", "prose");
    wrapper.appendChild(sanitize(html));
    return wrapper;
  }

  function textWords(value) {
    return String(value || "")
      .replace(/<[^>]*>/g, " ")
      .split(/\s+/)
      .filter(Boolean).length;
  }

  function readingMinutes() {
    var words = textWords(au.description);
    slides.forEach(function (slide) {
      words += textWords(slide.title) + textWords(slide.subtitle) + textWords(slide.html);
      if (slide.question) words += textWords(slide.question);
      (slide.options || []).forEach(function (option) {
        words += textWords(option.text);
      });
    });
    return Math.max(1, Math.round(words / 180));
  }

  function quizCount() {
    return slides.filter(function (slide) {
      return slide.type === "quiz";
    }).length;
  }

  function renderTitle(slide) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("p", "kicker", "Модуль " + (course.auIndex || 1) + " из " + (course.auCount || 1)));
    frag.appendChild(el("h2", "slide-title", slide.title || au.title || ""));
    if (slide.subtitle) frag.appendChild(el("p", "slide-subtitle", slide.subtitle));

    var intro = el("div", "prose");
    intro.appendChild(
      el(
        "p",
        null,
        au.description ||
          "В этом модуле вы разберёте ключевые понятия и проверите себя на практике."
      )
    );
    frag.appendChild(intro);

    var meta = el("div", "slide-meta");
    meta.appendChild(el("span", null, "≈ " + readingMinutes() + " мин"));
    meta.appendChild(el("span", null, slides.length + " слайдов"));
    var questions = quizCount();
    if (questions > 0) meta.appendChild(el("span", null, questions + " вопрос" + plural(questions)));
    frag.appendChild(meta);
    return frag;
  }

  function plural(n) {
    var mod10 = n % 10;
    var mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return "";
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return "а";
    return "ов";
  }

  function renderContent(slide) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("h2", "slide-title", slide.title || ""));
    if (slide.lead) frag.appendChild(el("p", "slide-subtitle", slide.lead));
    frag.appendChild(prose(slide.html));
    return frag;
  }

  function renderMedia(slide) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("h2", "slide-title", slide.title || ""));
    if (slide.lead) frag.appendChild(el("p", "slide-subtitle", slide.lead));

    var figure = el("figure", "media");
    var src = String(slide.src || "");
    var isVideo = /\.(mp4|webm|ogv)(\?|#|$)/i.test(src);
    var isAudio = /\.(mp3|wav|ogg|m4a|aac)(\?|#|$)/i.test(src);

    if (isVideo) {
      var video = document.createElement("video");
      video.controls = true;
      video.preload = "metadata";
      if (slide.poster) video.poster = slide.poster;
      var source = document.createElement("source");
      source.src = src;
      if (/\.webm/i.test(src)) source.type = "video/webm";
      if (/\.ogv/i.test(src)) source.type = "video/ogg";
      if (/\.mp4/i.test(src)) source.type = "video/mp4";
      video.appendChild(source);
      if (slide.captions) {
        var track = document.createElement("track");
        track.kind = "captions";
        track.src = slide.captions;
        track.label = "Субтитры";
        track.srclang = course.language || "ru";
        track.default = true;
        video.appendChild(track);
      }
      figure.appendChild(video);
    } else if (isAudio) {
      var audio = document.createElement("audio");
      audio.controls = true;
      audio.preload = "metadata";
      var audioSource = document.createElement("source");
      audioSource.src = src;
      if (/\.mp3/i.test(src)) audioSource.type = "audio/mpeg";
      audio.appendChild(audioSource);
      figure.appendChild(audio);
    } else {
      var img = document.createElement("img");
      img.src = src;
      img.alt = slide.alt || "";
      img.loading = "lazy";
      img.decoding = "async";
      figure.appendChild(img);
    }

    if (slide.caption) figure.appendChild(el("figcaption", null, slide.caption));

    if (!isVideo && !isAudio && src) {
      var open = el("a", "media-open", "Открыть изображение в полном размере");
      open.href = src;
      open.target = "_blank";
      open.rel = "noopener";
      figure.appendChild(open);
    }

    if (slide.transcript) {
      var details = el("details", "media-transcript");
      details.appendChild(el("summary", null, "Транскрипт"));
      details.appendChild(prose(slide.transcript));
      figure.appendChild(details);
    }

    frag.appendChild(figure);
    return frag;
  }

  function optionSet(slide) {
    return (slide.options || []).map(function (option, index) {
      return { option: option, index: index };
    });
  }

  function renderQuiz(slide) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("h2", "slide-title", slide.title || "Проверка знаний"));
    if (slide.question) frag.appendChild(el("p", "quiz-question", slide.question));
    if (slide.multiple) {
      frag.appendChild(el("p", "quiz-hint", "Выберите все верные варианты и нажмите «Проверить»."));
    } else {
      frag.appendChild(el("p", "quiz-hint", "Выберите один вариант и нажмите «Проверить»."));
    }

    var form = el("form", "quiz");
    form.noValidate = true;
    var fieldset = document.createElement("fieldset");
    fieldset.className = "options";
    var legend = el("legend", "visually-hidden", slide.question || "Варианты ответа");
    fieldset.appendChild(legend);

    optionSet(slide).forEach(function (entry) {
      var label = el("label", "option");
      var input = document.createElement("input");
      input.type = slide.multiple ? "checkbox" : "radio";
      input.name = "quiz-" + state.index;
      input.value = String(entry.index);
      label.appendChild(input);
      label.appendChild(el("span", "option-text", entry.option.text || ""));
      label.appendChild(el("span", "mark", ""));

      input.addEventListener("change", function () {
        var inputs = fieldset.querySelectorAll("input");
        Array.prototype.forEach.call(inputs, function (item) {
          item.closest(".option").classList.toggle("is-checked", item.checked);
        });
        var previous = form.querySelector(".quiz-feedback");
        if (previous) previous.parentNode.removeChild(previous);
        Array.prototype.forEach.call(fieldset.querySelectorAll(".option"), function (item) {
          item.classList.remove("is-correct", "is-wrong");
          var mark = item.querySelector(".mark");
          if (mark) mark.textContent = "";
        });
      });

      fieldset.appendChild(label);
    });

    form.appendChild(fieldset);

    var actions = el("div", "quiz-actions");
    var check = el("button", "btn btn-primary", "Проверить");
    check.type = "submit";
    actions.appendChild(check);
    form.appendChild(actions);
    frag.appendChild(form);

    var quizState = state.quiz[state.index];
    if (quizState && quizState.checked) {
      restoreQuizState(form, slide, quizState);
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      submitQuiz(form, fieldset, slide);
    });

    return frag;
  }

  function selectedIndexes(fieldset) {
    var values = [];
    Array.prototype.forEach.call(fieldset.querySelectorAll("input"), function (input) {
      if (input.checked) values.push(Number(input.value));
    });
    return values;
  }

  function correctIndexes(slide) {
    var values = [];
    (slide.options || []).forEach(function (option, index) {
      if (option.correct) values.push(index);
    });
    return values;
  }

  function sameSet(a, b) {
    if (a.length !== b.length) return false;
    var sortedA = a.slice().sort(function (x, y) {
      return x - y;
    });
    var sortedB = b.slice().sort(function (x, y) {
      return x - y;
    });
    return sortedA.every(function (value, index) {
      return value === sortedB[index];
    });
  }

  function submitQuiz(form, fieldset, slide) {
    var picked = selectedIndexes(fieldset);
    if (picked.length === 0) {
      toast("Выберите хотя бы один вариант ответа.");
      return;
    }

    var correct = correctIndexes(slide);
    var isCorrect = sameSet(picked, correct);
    var quizState = state.quiz[state.index];
    if (!quizState) {
      quizState = state.quiz[state.index] = { checked: false, firstCorrect: null, attempts: 0 };
    }
    if (quizState.attempts === 0) quizState.firstCorrect = isCorrect;
    quizState.attempts += 1;
    quizState.checked = true;
    quizState.picked = picked;

    markOptions(fieldset, picked, correct);
    showFeedback(form, slide, isCorrect);

    var check = form.querySelector('button[type="submit"]');
    if (check) check.textContent = "Проверить ещё раз";

    updateFooter();
  }

  function markOptions(fieldset, picked, correct) {
    Array.prototype.forEach.call(fieldset.querySelectorAll(".option"), function (label, index) {
      label.classList.toggle("is-checked", picked.indexOf(index) !== -1);
      label.classList.remove("is-correct", "is-wrong");
      var mark = label.querySelector(".mark");
      if (correct.indexOf(index) !== -1) {
        label.classList.add("is-correct");
        if (mark) mark.textContent = "✓";
      } else if (picked.indexOf(index) !== -1) {
        label.classList.add("is-wrong");
        if (mark) mark.textContent = "✕";
      }
    });
  }

  function showFeedback(form, slide, isCorrect) {
    var previous = form.querySelector(".quiz-feedback");
    if (previous) previous.parentNode.removeChild(previous);

    var box = el("div", "quiz-feedback " + (isCorrect ? "ok" : "bad"));
    var feedback = slide.feedback || {};
    var message = isCorrect
      ? feedback.correct || "Верно. Можно переходить к следующему слайду."
      : feedback.incorrect || "Пока неверно. Посмотрите на отмеченные варианты и попробуйте ещё раз.";
    box.appendChild(el("p", null, message));
    form.insertBefore(box, form.querySelector(".quiz-actions"));
  }

  function restoreQuizState(form, slide, quizState) {
    if (!quizState || !quizState.checked) return;
    var fieldset = form.querySelector(".options");
    var picked = quizState.picked || [];
    Array.prototype.forEach.call(fieldset.querySelectorAll("input"), function (input) {
      input.checked = picked.indexOf(Number(input.value)) !== -1;
      input.closest(".option").classList.toggle("is-checked", input.checked);
    });
    markOptions(fieldset, picked, correctIndexes(slide));
    showFeedback(form, slide, !!quizState.firstCorrect);
    var check = form.querySelector('button[type="submit"]');
    if (check) check.textContent = "Проверить ещё раз";
  }

  function renderSummary(slide) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("p", "kicker", "Итоги модуля"));
    frag.appendChild(el("h2", "slide-title", slide.title || "Что вы освоили"));
    if (slide.lead) frag.appendChild(el("p", "slide-subtitle", slide.lead));
    frag.appendChild(prose(slide.html));
    return frag;
  }

  function renderSlide() {
    var slide = slides[state.index] || {};
    els.slide.innerHTML = "";
    var frag;
    switch (slide.type) {
      case "title":
        frag = renderTitle(slide);
        break;
      case "media":
        frag = renderMedia(slide);
        break;
      case "quiz":
        frag = renderQuiz(slide);
        break;
      case "summary":
        frag = renderSummary(slide);
        break;
      default:
        frag = renderContent(slide);
    }
    els.slide.appendChild(frag);
    els.slide.classList.remove("is-entering");
    void els.slide.offsetWidth;
    els.slide.classList.add("is-entering");
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      els.slide.classList.remove("is-entering");
    }
  }

  function buildToc(container) {
    if (!container) return;
    container.innerHTML = "";
    slides.forEach(function (slide, index) {
      var item = document.createElement("li");
      var button = document.createElement("button");
      button.type = "button";
      button.setAttribute("data-index", String(index));
      button.appendChild(el("span", "num", String(index + 1)));
      button.appendChild(el("span", "label", slide.title || "Слайд " + (index + 1)));
      button.addEventListener("click", function () {
        go(index);
        if (els.mobileToc) els.mobileToc.open = false;
      });
      item.appendChild(button);
      container.appendChild(item);
    });
  }

  function updateToc() {
    [els.toc, els.tocMobile].forEach(function (container) {
      if (!container) return;
      Array.prototype.forEach.call(container.querySelectorAll("button"), function (button) {
        var index = Number(button.getAttribute("data-index"));
        if (index === state.index && !state.completed) {
          button.setAttribute("aria-current", "step");
        } else {
          button.removeAttribute("aria-current");
        }
      });
    });
  }

  function updateProgress() {
    var percent = Math.round(((state.index + 1) / Math.max(1, slides.length)) * 100);
    if (state.completed) percent = 100;
    if (els.progress) els.progress.style.width = percent + "%";
    if (els.progressWrap) {
      els.progressWrap.setAttribute("aria-valuenow", String(percent));
    }
    if (els.counter) {
      els.counter.textContent = state.completed
        ? "Модуль завершён"
        : state.index + 1 + " / " + slides.length;
    }
  }

  function updateFooter() {
    var last = state.index >= slides.length - 1;
    var slide = slides[state.index] || {};
    var quizState = state.quiz[state.index];
    var blocked = !state.completed && slide.type === "quiz" && !(quizState && quizState.checked);

    if (els.prev) {
      els.prev.disabled = state.completed || state.index === 0;
    }
    if (els.next) {
      els.next.disabled = state.completed || blocked;
      els.next.textContent = state.completed
        ? "Модуль завершён"
        : last
        ? "Завершить модуль"
        : "Далее";
      if (blocked) {
        els.next.title = "Сначала ответьте на вопрос";
      } else {
        els.next.removeAttribute("title");
      }
    }
  }

  function go(index) {
    if (!slides.length) return;
    var next = Math.max(0, Math.min(slides.length - 1, index));
    state.index = next;
    renderSlide();
    updateToc();
    updateProgress();
    updateFooter();
    if (runtime && runtime.slide) runtime.slide(next, (slides[next] || {}).title || "");
    try {
      var base = window.location.pathname + window.location.search;
      window.history.replaceState(null, "", base + "#slide-" + (next + 1));
    } catch (e) {
      /* file:// may refuse history updates in some browsers */
    }
  }

  function computeScore() {
    var quizzes = [];
    slides.forEach(function (slide, index) {
      if (slide.type === "quiz") quizzes.push(index);
    });
    if (quizzes.length === 0) return 1;
    var correct = quizzes.reduce(function (sum, index) {
      var quizState = state.quiz[index];
      return sum + (quizState && quizState.firstCorrect ? 1 : 0);
    }, 0);
    return correct / quizzes.length;
  }

  function firstUnanswered() {
    for (var index = 0; index < slides.length; index += 1) {
      if (slides[index].type === "quiz") {
        var quizState = state.quiz[index];
        if (!quizState || !quizState.checked) return index;
      }
    }
    return -1;
  }

  function renderCompletion(score, passed) {
    els.slide.innerHTML = "";
    var box = el("div", "completion");
    var badge = el("div", "completion-badge " + (passed ? "ok" : "bad"), passed ? "✓" : "!");
    badge.setAttribute("aria-hidden", "true");
    box.appendChild(badge);
    box.appendChild(el("h2", null, passed ? "Модуль пройден" : "Порог пока не достигнут"));
    box.appendChild(
      el(
        "p",
        null,
        passed
          ? "Результат зафиксирован. Можно вернуться к материалам или пройти модуль заново."
          : "Вы ответили верно не на все вопросы. Разберите обратную связь и попробуйте снова."
      )
    );

    var scoreLine = el("div", "score-line");
    scoreLine.appendChild(el("strong", null, Math.round(score * 100) + "%"));
    scoreLine.appendChild(el("span", null, "порог " + Math.round(mastery * 100) + "%"));
    box.appendChild(scoreLine);

    var actions = el("div", "completion-actions");
    var restart = el("button", "btn btn-primary", "Пройти заново");
    restart.type = "button";
    restart.addEventListener("click", restartCourse);
    actions.appendChild(restart);
    var review = el("button", "btn btn-ghost", "Вернуться к содержанию");
    review.type = "button";
    review.addEventListener("click", function () {
      var first = els.toc && els.toc.querySelector("button");
      if (first) first.focus();
      else if (els.slide) els.slide.focus();
    });
    actions.appendChild(review);
    box.appendChild(actions);
    els.slide.appendChild(box);

    updateToc();
    updateProgress();
    updateFooter();
  }

  function finish() {
    if (state.completed) return;
    var unanswered = firstUnanswered();
    if (unanswered !== -1) {
      go(unanswered);
      toast("Ответьте на вопрос, чтобы завершить модуль.");
      return;
    }
    var score = computeScore();
    var passed = score + 1e-9 >= mastery;
    state.completed = true;
    renderCompletion(score, passed);
    if (runtime && runtime.complete) runtime.complete({ score: score, passed: passed });
  }

  function restartCourse() {
    state.index = 0;
    state.quiz = {};
    state.completed = false;
    go(0);
  }

  function nextSlide() {
    if (state.completed) return;
    if (state.index >= slides.length - 1) {
      finish();
      return;
    }
    var slide = slides[state.index] || {};
    var quizState = state.quiz[state.index];
    if (slide.type === "quiz" && !(quizState && quizState.checked)) {
      toast("Сначала ответьте на вопрос.");
      return;
    }
    go(state.index + 1);
  }

  function prevSlide() {
    if (state.index === 0) return;
    go(state.index - 1);
  }

  buildToc(els.toc);
  buildToc(els.tocMobile);

  if (els.prev) els.prev.addEventListener("click", prevSlide);
  if (els.next) els.next.addEventListener("click", nextSlide);

  document.addEventListener("keydown", function (event) {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    var tag = String((event.target && event.target.tagName) || "").toLowerCase();
    if (["input", "textarea", "select", "button", "a", "summary"].indexOf(tag) !== -1) return;
    if (event.key === "ArrowRight") {
      event.preventDefault();
      nextSlide();
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      prevSlide();
    } else if (event.key === "Home") {
      event.preventDefault();
      go(0);
    } else if (event.key === "End") {
      event.preventDefault();
      go(slides.length - 1);
    }
  });

  window.addEventListener("error", function (event) {
    if (event && event.message) toast("Ошибка в курсе: " + event.message);
  });

  window.addEventListener("hashchange", function () {
    var match = window.location.hash.match(/^#slide-(\d+)$/);
    if (match) go(Number(match[1]) - 1);
  });

  var hashMatch = window.location.hash.match(/^#slide-(\d+)$/);
  var startIndex = hashMatch ? Number(hashMatch[1]) - 1 : 0;
  go(Math.max(0, Math.min(slides.length - 1, startIndex)));
})();
