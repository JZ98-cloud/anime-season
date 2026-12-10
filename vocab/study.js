// 学习流程：新词介绍 → 本轮巩固 → 按间隔复习；卡片、选择、拼写、听音四种题型
(function(){
"use strict";
var A = window.App, esc = A.esc, stage, punchEl, aiCache = {};
var St = A.Study = {q:[], pos:0, graded:0, ok:0, newN:0, revN:0, mode:"", phase:"ask", opts:[], answered:null, hints:0, aiOpen:false, aiBusy:false};
function card(){ return St.q[St.pos]; }

St.build = function(extra){
  var d = A.dueList(), seen = new Set(d.learn.concat(d.due));
  var rev = d.due.slice(0, 200).map(function(id){ return {id:id, k:"review"}; });
  var nw = A.pickNew(A.newLeft() + (extra||0), seen).map(function(id){ return {id:id, k:"intro"}; });
  var q = d.learn.map(function(id){ return {id:id, k:"quiz", n:0}; }), i = 0, j = 0;
  while (i < rev.length || j < nw.length) {
    for (var k = 0; k < 3 && i < rev.length; k++) q.push(rev[i++]);
    if (j < nw.length) q.push(nw[j++]);
  }
  St.q = q; St.pos = 0; St.graded = 0; St.ok = 0; St.newN = 0; St.revN = 0;
  St.show();
};
St.snapshot = function(){ return {q:St.q, pos:St.pos, g:St.graded, ok:St.ok, nn:St.newN, rv:St.revN}; };
St.rebuildIfFresh = function(){ if (!St.graded && !St.newN) St.build(0); else punch(); };

function modeFor(it){
  var w = A.byId[it.id], st = A.S[it.id] || {}, m = A.set.mode, long = w.w.split(/\s+/).length > 3;
  if (it.k === "intro") return "intro";
  if (m !== "mix") { if (m === "listen" && !A.Speech.ok()) return "choice"; if (m === "spell" && long) return "zh2en"; return m; }
  if (it.k === "quiz") return (it.n||0) % 2 ? "zh2en" : "choice";
  var all = ["flash","choice","spell","zh2en","listen"].filter(function(x){ return !(x === "listen" && !A.Speech.ok()) && !(x === "spell" && long); });
  return all[((st.r||0) + A.hash(it.id)) % all.length];
}

St.show = function(){
  St.phase = "ask"; St.answered = null; St.hints = 0; St.aiOpen = false; St.opts = [];
  var it = card();
  if (!it) { renderDone(); return; }
  var w = A.byId[it.id], st = A.S[it.id];
  if (!w || (st && st.k) || (it.k === "intro" && !A.isNew(st))) { St.q.splice(St.pos, 1); return St.show(); }
  St.mode = modeFor(it);
  if (St.mode === "choice" || St.mode === "listen") St.opts = A.shuffle([w].concat(A.distract(w, "zh", 3)));
  if (St.mode === "zh2en") St.opts = A.shuffle([w].concat(A.distract(w, "w", 3)));
  render();
  if (St.mode === "listen" || (A.set.auto && St.mode !== "zh2en" && St.mode !== "spell")) A.Speech.say(w.w);
  if (St.mode === "spell") setTimeout(function(){ var i = document.getElementById("spIn"); if (i) i.focus({preventScroll:true}); }, 30);
};

function sayBtn(big){ return A.Speech.ok() ? '<button class="say' + (big ? ' big' : '') + '" data-act="say" aria-label="朗读">' + A.ICON.say + '</button>' : ''; }
function ipa(w){ return '<div class="ipa">' + (w.p ? '/' + esc(w.p) + '/' : '') + (w.pos ? '<em>' + esc(w.pos) + '</em>' : '') + '</div>'; }
function wordBlock(w){ return '<h2 class="word">' + esc(w.w) + '</h2>' + ipa(w) + sayBtn(); }
function face(w, m){
  var done = !!St.answered;
  if (m === "intro") return '<p class="ask">新词，先认识一下</p>' + wordBlock(w);
  if (m === "flash") return (St.phase === "show" ? '' : '<p class="ask">先想想它的意思，再翻面</p>') + wordBlock(w);
  if (m === "choice") return (done ? '' : '<p class="ask">选出中文意思</p>') + wordBlock(w);
  if (done) return wordBlock(w);
  if (m === "zh2en") return '<p class="ask">选出对应的英式说法</p><h2 class="word zhq">' + esc(w.zh) + '</h2>' + '<div class="ipa"><em>' + esc(w.pos) + '</em></div>';
  if (m === "listen") return '<p class="ask">听发音，选出意思</p>' + sayBtn(true);
  var b = w.ex ? A.blankEx(w.ex, w.w) : "";
  return '<p class="ask">拼出英式写法</p><h2 class="word zhq">' + esc(w.zh) + '</h2>' + ipa(w) + (b ? '<p class="ex" style="margin:12px 0 0">' + b + '</p>' : '');
}
function optsHtml(w, m){
  var f = m === "zh2en" ? "w" : "zh", a = St.answered;
  return '<div class="opts">' + St.opts.map(function(o, i){
    var c = "opt" + (a ? (o.id === w.id ? " ok" : a.pick === i ? " no" : "") : "");
    return '<button class="' + c + '" data-act="opt" data-i="' + i + '"' + (a ? ' disabled' : '') + '><kbd>' + (i + 1) + '</kbd><span>' + esc(o[f]) + '</span></button>';
  }).join("") + '</div>';
}
function hintText(w){ if (!St.hints) return ""; var s = w.w, o = ""; for (var i = 0; i < s.length; i++) o += (i < St.hints || !/[A-Za-z]/.test(s[i])) ? s[i] : "_"; return o; }
function spellHtml(w){
  var a = St.answered;
  return '<form class="spell" id="spForm"><input id="spIn" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" enterkeyhint="done" aria-label="输入英文"' + (a ? ' disabled value="' + esc(a.input) + '"' : '') + '>'
    + (a ? '' : '<button class="sbtn dark" type="submit">提交</button><button class="sbtn" type="button" data-act="hint">提示</button>')
    + '<div class="hint" id="spHint">' + esc(hintText(w)) + '</div>'
    + (a ? '<div class="fb ' + (a.q > 1 ? 'ok' : 'no') + '">' + esc(a.msg) + '</div>' : '') + '</form>';
}
function backHtml(w){
  var st = A.S[w.id], meta = [], h = '<div class="back"><p class="zh">' + esc(w.zh) + '</p>';
  if (w.ex) h += '<p class="ex">' + A.markEx(w.ex, w.w) + '</p>';
  if (w.us) meta.push('<span>美式 <b>' + esc(w.us) + '</b></span>');
  if (!w.mine) meta.push('<span>' + (A.LEVELS[(w.lv || 1) - 1] || ["", ""])[1] + '词</span>');
  if (st && st.s === 2 && st.i) meta.push('<span>当前间隔 ' + A.fmtI(st.i) + '</span>');
  if (meta.length) h += '<div class="meta">' + meta.join("") + '</div>';
  if (w.n) h += '<p class="note">' + esc(w.n) + '</p>';
  if (A.AI.s) h += '<button class="aibtn" data-act="ai">' + (St.aiOpen ? '收起讲解' : '问问 Claude：更多例句和用法') + '</button><div class="aiout" id="aiOut"' + (St.aiOpen ? '' : ' hidden') + '>' + esc(aiCache[w.id] || '') + '</div>';
  return h + '</div>';
}
function actsHtml(it, m){
  var a = St.answered, p = A.preview(it.id, it.k);
  if (m === "intro") return '<div class="acts two"><button class="btn" data-act="kill">我认识，斩掉<small>不再出现</small></button><button class="btn pri" data-act="remember">记住了，下一个<small>空格</small></button></div>';
  if (m === "flash") {
    if (St.phase !== "show") return '<div class="acts one"><button class="btn pri" data-act="reveal">显示答案<small>空格</small></button></div>';
    var L = ["忘了","模糊","记得","简单"], C = ["again","","pri","easy"];
    return '<div class="acts">' + L.map(function(l, i){ return '<button class="btn ' + C[i] + '" data-act="g" data-q="' + (i + 1) + '">' + l + '<small>' + p[i] + '</small></button>'; }).join("") + '</div>';
  }
  if (!a) return '<div class="acts one"><button class="btn" data-act="giveup">不会，看答案</button></div>';
  if (a.q >= 3) return '<div class="acts two"><button class="btn easy" data-act="cont" data-q="4">太简单<small>' + p[3] + '</small></button><button class="btn pri" data-act="cont">继续<small>空格 · ' + p[2] + '</small></button></div>';
  return '<div class="acts one"><button class="btn pri" data-act="cont">继续<small>' + (a.q === 1 ? '这个词稍后再考一次' : '空格 · ' + p[1]) + '</small></button></div>';
}
function render(){
  var it = card(), w = A.byId[it.id], m = St.mode;
  var showBack = m === "intro" || (m === "flash" && St.phase === "show") || !!St.answered;
  var no = w.mine ? "我的生词" : "No. " + String(w.o + 1).padStart(4, "0");
  var kind = it.k === "intro" ? "新词" : it.k === "quiz" ? "巩固" : "复习";
  var h = '<article class="ticket' + (w.c === "euro" ? ' eu' : '') + '"><div class="stub"><span>' + esc(A.NAME[w.c] || "") + ' · ' + kind + '</span><span class="no">' + esc(no) + '</span></div>'
    + '<div class="face">' + face(w, m) + '</div>'
    + (St.opts.length ? optsHtml(w, m) : '') + (m === "spell" ? spellHtml(w) : '')
    + (showBack ? '<div class="perf"></div>' + backHtml(w) : '') + '</article>' + actsHtml(it, m);
  stage.innerHTML = h;
  punch();
}
function punch(){
  var n = St.q.length, p = Math.min(St.pos, n);
  if (!n) { punchEl.innerHTML = ""; return; }
  punchEl.innerHTML = (n <= 40 ? St.q.map(function(_, i){ return '<i class="' + (i < p ? 'd' : i === p ? 'c' : '') + '"></i>'; }).join("")
    : '<div class="pbar"><span style="width:' + Math.round(p * 100 / n) + '%"></span></div>') + '<span class="pnum">' + p + ' / ' + n + '</span>';
}
function renderDone(){
  var r = A.dayRec(), acc = St.graded ? Math.round(St.ok * 100 / St.graded) : null, t1 = A.today() + 1, none = !St.q.length;
  var tm = A.words.filter(function(w){ var s = A.S[w.id]; return s && s.s === 2 && !s.k && s.d === t1; }).length;
  var left = A.pickNew(1).length > 0;
  stage.innerHTML = '<article class="ticket"><div class="stub"><span>' + (none ? '今天没有待办' : '今日完成') + '</span><span class="no">' + A.dkey(A.today()) + '</span></div>'
    + '<div class="done"><div class="big">' + (r.n || 0) + '</div><p>今天一共练了 ' + (r.n || 0) + ' 次' + (acc != null ? '，这一轮答对 ' + acc + '%' : '') + '，新学 ' + (r.nw || 0) + ' 个词</p>'
    + '<p>已连续学习 ' + A.streak() + ' 天 · 明天有 ' + tm + ' 个词要复习</p></div></article>'
    + '<div class="acts two"><button class="btn" data-act="gowords">去词库看看</button>'
    + (left ? '<button class="btn pri" data-act="more5">再学 5 个新词<small>超出每日计划</small></button>' : '<button class="btn" disabled>所选场景的新词都学完了</button>') + '</div>';
  punch();
}

function answer(q, pick, extra){
  var w = A.byId[card().id];
  St.answered = Object.assign({q:q, pick:pick, msg:"", input:""}, extra || {});
  St.phase = "show"; render();
  if (A.set.auto && (St.mode === "zh2en" || St.mode === "spell")) A.Speech.say(w.w);
}
function commit(q){
  var it = card(), again = A.grade(it.id, q, it.k);
  St.graded++; if (q > 1) St.ok++; if (it.k === "review") St.revN++;
  if (again) St.q.splice(Math.min(St.q.length, St.pos + 1 + again), 0, {id:it.id, k:"quiz", n:(it.n || 0) + 1});
  St.pos++; St.show(); A.emit("progress");
}
function pickOpt(i){ var w = A.byId[card().id]; answer(St.opts[i].id === w.id ? 3 : 1, i); }
function submitSpell(){
  var w = A.byId[card().id], inp = document.getElementById("spIn"), v = inp ? inp.value : "", r = A.check(v, w), q, msg;
  if (r === "empty") { if (inp) inp.focus(); return; }
  if (r === "ok") { q = St.hints ? 2 : 3; msg = St.hints ? "对了（用了提示）" : "完全正确"; }
  else if (r === "usspell") { q = 2; msg = "这是美式拼写，英式写作 " + w.w; }
  else if (r === "usword") { q = 1; msg = "这是美式说法，英国人说 " + w.w; }
  else if (r === "typo") { q = 2; msg = "差一点，正确拼写是 " + w.w; }
  else { q = 1; msg = "正确答案：" + w.w; }
  answer(q, -1, {input:v, msg:msg});
}
function toggleAI(w){
  St.aiOpen = !St.aiOpen;
  var out = document.getElementById("aiOut"), btn = stage.querySelector('[data-act="ai"]');
  if (!out) return;
  out.hidden = !St.aiOpen; if (btn) btn.textContent = St.aiOpen ? "收起讲解" : "问问 Claude：更多例句和用法";
  if (!St.aiOpen || aiCache[w.id] || St.aiBusy) return;
  St.aiBusy = true; out.textContent = "正在请 Claude 讲解……";
  var put = function(t){ var o = document.getElementById("aiOut"); if (o && card() && card().id === w.id) o.textContent = t; };
  A.AI.explain(w, put).then(function(t){ aiCache[w.id] = t; put(t); }).catch(function(e){
    var c = e && e.code;
    put(c === "rate_limited" ? "请求太频繁了，稍等一会儿再试" : c === "not_granted" ? "没有获得使用 Claude 的许可" : "这次没能拿到讲解，可以稍后再试");
    if (c === "not_granted") A.AI.s = null;
  }).then(function(){ St.aiBusy = false; });
}
function act(name, el){
  var it = card(), w = it && A.byId[it.id];
  if (name === "more5") { St.build(5); A.emit("progress"); return; }
  if (name === "gowords") { location.hash = "#words"; return; }
  if (!it) return;
  if (name === "say") A.Speech.say(w.w);
  else if (name === "remember") { A.introduce(it.id); St.newN++; St.q.splice(Math.min(St.q.length, St.pos + 5), 0, {id:it.id, k:"quiz", n:0}); St.pos++; St.show(); A.emit("progress"); }
  else if (name === "kill") {
    A.kill(it.id, 1);
    var r = A.pickNew(1, new Set(St.q.map(function(x){ return x.id; })));
    if (r.length) St.q.splice(St.pos + 1, 0, {id:r[0], k:"intro"});
    St.pos++; St.show(); A.toast("已斩掉「" + w.w + "」，可以在词库里恢复"); A.emit("progress");
  }
  else if (name === "reveal") { St.phase = "show"; render(); }
  else if (name === "g") commit(+el.dataset.q);
  else if (name === "opt") { if (!St.answered) pickOpt(+el.dataset.i); }
  else if (name === "giveup") answer(1, -1, {msg:"没关系，先看一眼，稍后再考你"});
  else if (name === "cont") { if (St.answered) commit(el && el.dataset.q ? +el.dataset.q : St.answered.q); }
  else if (name === "hint") { St.hints = Math.min(w.w.length - 1, St.hints + 1); document.getElementById("spHint").textContent = hintText(w); var i = document.getElementById("spIn"); if (i) i.focus(); }
  else if (name === "ai") toggleAI(w);
}

St.init = function(snap){
  stage = document.getElementById("stage"); punchEl = document.getElementById("punch");
  stage.addEventListener("click", function(e){ var b = e.target.closest("[data-act]"); if (b && stage.contains(b) && !b.disabled) act(b.dataset.act, b); });
  stage.addEventListener("submit", function(e){ e.preventDefault(); if (e.target.id === "spForm" && !St.answered) submitSpell(); });
  document.addEventListener("keydown", function(e){
    if (document.getElementById("v-learn").hidden || e.metaKey || e.ctrlKey || e.altKey) return;
    var tag = (e.target && e.target.tagName) || "", k = e.key, it = card();
    if (/INPUT|TEXTAREA|SELECT/.test(tag) || !it) return;
    if (k === " " || k === "Enter") {
      if (tag === "BUTTON") return;
      e.preventDefault();
      if (St.mode === "intro") act("remember");
      else if (St.mode === "flash" && St.phase !== "show") act("reveal");
      else if (St.answered) act("cont");
    } else if (/^[1-4]$/.test(k)) {
      var n = +k;
      if (St.mode === "flash" && St.phase === "show") commit(n);
      else if (St.opts.length && !St.answered && n <= St.opts.length) pickOpt(n - 1);
      else if (St.answered && n === 4 && St.answered.q >= 3) commit(4);
    } else if (k === "r" || k === "R") A.Speech.say(A.byId[it.id].w);
  });
  if (snap && snap.q && snap.q.length) {
    St.q = snap.q.filter(function(x){ return A.byId[x.id]; }); St.pos = Math.min(snap.pos || 0, St.q.length);
    St.graded = snap.g || 0; St.ok = snap.ok || 0; St.newN = snap.nn || 0; St.revN = snap.rv || 0; St.show();
  } else St.build(0);
};
})();
