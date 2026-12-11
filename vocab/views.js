// 页头数字、页面切换、首次引导、词库、统计、设置，以及启动
(function(){
"use strict";
var A = window.App, esc = A.esc, VIEWS = ["learn","words","stats","prefs"], wLimit = 80, open = null, resetArm = 0, posTmp = "";
function $(id){ return document.getElementById(id); }
function profItems(){ return Object.keys(A.PROFILES).map(function(k){ return [k, A.PROFILES[k].n]; }); }
function dailyItems(){ return A.DAILY.map(function(n){ return [n, n + " 个"]; }); }
function chips(el, items, isOn, pick, cls){
  el.querySelectorAll(".chip").forEach(function(c){ c.remove(); });
  items.forEach(function(it){
    var b = document.createElement("button");
    b.type = "button"; b.className = "chip" + (cls ? " " + cls(it[0]) : ""); b.textContent = it[1];
    b.setAttribute("aria-pressed", String(!!isOn(it[0]))); b.onclick = function(){ pick(it[0]); };
    el.appendChild(b);
  });
}
function setPref(k, v){ A.set[k] = v; A.saveSet(); A.Study.rebuildIfFresh(); renderOnb(); if (!$("v-prefs").hidden) renderPrefs(); }

function route(){
  var h = (location.hash || "").replace("#", ""); if (VIEWS.indexOf(h) < 0) h = "learn";
  VIEWS.forEach(function(v){ $("v-" + v).hidden = v !== h; });
  document.querySelectorAll("#nav button").forEach(function(b){ if (b.dataset.v === h) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  if (h === "words") renderWords(true);
  if (h === "stats") renderStats();
  if (h === "prefs") renderPrefs();
}

function heat(el, days){
  var t0 = A.today(), start = t0 - days + 1, h = "";
  start -= (new Date(start * 864e5).getUTCDay() + 6) % 7;
  for (var n = start; n <= t0; n++) {
    var r = A.days[A.dkey(n)], c = r ? (r.n || 0) : 0, l = !c ? "" : c < 10 ? "l1" : c < 30 ? "l2" : c < 60 ? "l3" : "l4";
    h += '<i class="' + l + (n === t0 ? ' t' : '') + '" title="' + A.dkey(n) + '：' + c + ' 次"></i>';
  }
  el.innerHTML = h;
}
function header(){
  var d = A.dueList(), r = A.dayRec(), St = A.Study, s = $("sync");
  $("tDue").textContent = d.learn.length + d.due.length;
  $("tNew").textContent = (r.nw || 0) + "/" + A.set.daily;
  $("tStreak").textContent = A.streak();
  s.className = "sync" + (A.sync === "cloud" ? " on" : "");
  s.textContent = A.sync === "cloud" ? "已云端同步" : A.sync === "error" ? "同步暂停，已存本机" : "本机保存";
  $("rRev").textContent = St.revN; $("rNew").textContent = St.newN;
  $("rAcc").textContent = St.graded ? Math.round(St.ok * 100 / St.graded) + "%" : "–";
  heat($("miniHeat"), 35);
}
function renderOnb(){
  $("onb").hidden = !!A.set.seen;
  if (A.set.seen) return;
  chips($("onbProfile"), profItems(), function(v){ return A.set.profile === v; }, function(v){ setPref("profile", v); });
  chips($("onbLevel"), A.LEVELS, function(v){ return A.set.level === v; }, function(v){ setPref("level", v); });
  chips($("onbDaily"), dailyItems(), function(v){ return A.set.daily === v; }, function(v){ setPref("daily", v); });
}

// ---------- 词库 ----------
var LAB = {"new":"未学", learn:"学习中", master:"已掌握", known:"已斩"}, CLS = {"new":"", learn:"s1", master:"s2", known:"k"};
function filtered(){
  var q = $("q").value.trim().toLowerCase(), sc = $("fScene").value, fs = $("fStatus").value;
  return A.words.filter(function(w){
    var st = A.S[w.id];
    if (sc && w.c !== sc) return false;
    if (fs === "star" ? !(st && st.f) : fs && A.status(w.id) !== fs) return false;
    return !q || (w.w + " " + w.us + " " + w.zh).toLowerCase().indexOf(q) >= 0;
  });
}
function detailHtml(w, s){
  var h = '<div class="wd">' + (w.ex ? '<p>' + A.markEx(w.ex, w.w) + '</p>' : '') + (w.us ? '<p>美式：<b>' + esc(w.us) + '</b></p>' : '')
    + (w.n ? '<p class="sub">' + esc(w.n) + '</p>' : '') + '<p class="sub">' + esc(A.NAME[w.c] || "") + (w.mine ? '' : ' · ' + A.LEVELS[(w.lv || 1) - 1][1] + '词') + '</p><div class="ab">';
  h += s === "known" ? '<button class="sbtn" data-act="unkill">恢复学习</button>' : '<button class="sbtn" data-act="kill">我认识，斩掉</button>';
  if (s === "learn" || s === "master") h += '<button class="sbtn" data-act="reset">重新学</button>';
  if (s === "new") h += '<button class="sbtn dark" data-act="now">现在就学</button>';
  if (w.mine) h += '<button class="sbtn" data-act="del">删除这个生词</button>';
  return h + '</div></div>';
}
function rowHtml(w){
  var st = A.S[w.id], s = A.status(w.id), f = st && st.f;
  return '<li data-id="' + esc(w.id) + '"><div class="wr" data-act="open">'
    + '<button class="ico s" data-act="say" aria-label="朗读">' + A.ICON.say + '</button>'
    + '<div class="w">' + esc(w.w) + '<small>' + (w.p ? '/' + esc(w.p) + '/ ' : '') + esc(w.pos) + '</small></div>'
    + '<div class="z">' + esc(w.zh) + '</div>'
    + '<span class="dot ' + CLS[s] + '">' + LAB[s] + (s === "learn" || s === "master" ? ' · ' + A.fmtI(Math.max(1, +st.i || 1)) : '') + '</span>'
    + '<button class="ico f' + (f ? ' on' : '') + '" data-act="star" aria-label="收藏" aria-pressed="' + !!f + '">' + (f ? A.ICON.star : A.ICON.starO) + '</button></div>'
    + (open === w.id ? detailHtml(w, s) : '') + '</li>';
}
function renderWords(reset){
  if (reset) wLimit = 80;
  var list = filtered();
  $("wCount").textContent = "共 " + list.length + " 个" + (list.length !== A.words.length ? "（全部 " + A.words.length + " 个）" : "") + " · 点一行看例句";
  $("wl").innerHTML = list.slice(0, wLimit).map(rowHtml).join("") || '<li style="padding:18px 0;color:var(--mut)">没有符合条件的词</li>';
  $("more").hidden = list.length <= wLimit;
}

// ---------- 统计 ----------
function fig(v, label){ return '<div><b>' + esc(v) + '</b><span>' + esc(label) + '</span></div>'; }
function renderStats(){
  var m = 0, l = 0, tot = 0, ok = 0, t0 = A.today(), fc = [0,0,0,0,0,0,0], wd = ["周一","周二","周三","周四","周五","周六","周日"];
  A.words.forEach(function(w){ var s = A.status(w.id); if (s === "master") m++; else if (s === "learn") l++; });
  Object.keys(A.days).forEach(function(k){ tot += A.days[k].n || 0; ok += A.days[k].ok || 0; });
  $("figs").innerHTML = fig(m + l, "已学的词（共 " + A.words.length + " 个）") + fig(m, "已掌握") + fig(A.streak(), "天连续学习") + fig(tot ? Math.round(ok * 100 / tot) + "%" : "–", "累计答对率");
  heat($("bigHeat"), 112);
  $("heatCap").textContent = "今天练了 " + (A.dayRec().n || 0) + " 次 · 共 " + Object.keys(A.days).filter(function(k){ return (A.days[k].n || 0) > 0; }).length + " 天有练习，累计 " + tot + " 次";
  A.words.forEach(function(w){ var st = A.S[w.id]; if (!st || st.k || !st.s) return; var k = (st.s === 1 ? t0 : Math.max(t0, st.d || t0)) - t0; if (k < 7) fc[k]++; });
  var mx = Math.max.apply(null, fc.concat([1]));
  $("fc").innerHTML = fc.map(function(n, i){
    var lab = i === 0 ? "今天" : i === 1 ? "明天" : wd[(new Date((t0 + i) * 864e5).getUTCDay() + 6) % 7];
    return '<div class="r"><span>' + lab + '</span><div class="track"><i class="b" style="width:' + (n * 100 / mx) + '%"></i></div><span class="num">' + n + ' 个</span></div>';
  }).join("");
  $("sc").innerHTML = A.SCN.map(function(s){
    var ws = A.words.filter(function(w){ return w.c === s[0]; }), a = 0, b = 0;
    if (!ws.length) return "";
    ws.forEach(function(w){ var x = A.status(w.id); if (x === "master") a++; else if (x === "learn") b++; });
    return '<div class="r"><span>' + esc(s[1]) + '</span><div class="track"><i class="m" style="width:' + (a * 100 / ws.length) + '%"></i><i class="s" style="width:' + (b * 100 / ws.length) + '%"></i></div><span class="num">' + (a + b) + ' / ' + ws.length + '</span></div>';
  }).join("");
}

// ---------- 设置 ----------
function voices(){
  var S = A.Speech, sel = $("pVoice"), msg = $("pVoiceMsg");
  if (!window.speechSynthesis) { sel.hidden = true; msg.textContent = S.tts ? "使用 Claude 的朗读声音。" : "这个浏览器不支持朗读。"; return; }
  var gb = S.gb(), rest = S.list.filter(function(v){ return gb.indexOf(v) < 0; });
  sel.innerHTML = '<option value="">自动（优先英式口音）</option>' + gb.concat(rest).map(function(v){ return '<option value="' + esc(v.name) + '">' + esc(v.name + " · " + v.lang) + '</option>'; }).join("");
  sel.value = A.set.voice || "";
  msg.textContent = gb.length ? "这台设备有 " + gb.length + " 个英式（en-GB）声音。" : S.list.length ? "这台设备没有英式声音，暂用其他英语口音；可在系统设置里下载“英语（英国）”语音。" : "声音列表还在加载，或这台设备没有英语语音。";
}
function renderPrefs(){
  chips($("pProfile"), profItems(), function(v){ return A.set.profile === v; }, function(v){ setPref("profile", v); });
  chips($("pLevel"), A.LEVELS, function(v){ return A.set.level === v; }, function(v){ setPref("level", v); });
  chips($("pDaily"), dailyItems(), function(v){ return A.set.daily === v; }, function(v){ setPref("daily", v); });
  chips($("pScenes"), A.SCN.filter(function(s){ return s[0] !== "mine"; }), function(v){ return A.set.scenes.indexOf(v) >= 0; }, function(v){
    var sc = A.set.scenes.slice(), i = sc.indexOf(v);
    if (i >= 0) { if (sc.length === 1) { A.toast("至少保留一个场景"); return; } sc.splice(i, 1); } else sc.push(v);
    setPref("scenes", sc);
  }, function(v){ return v === "euro" ? "eu" : ""; });
  chips($("pMode"), A.MODES, function(v){ return A.set.mode === v; }, function(v){ setPref("mode", v); });
  $("pAuto").checked = !!A.set.auto; $("pRate").value = A.set.rate;
  voices();
  $("pSync").textContent = A.sync === "cloud" ? "进度保存在你的 Claude 账号里，换台设备打开也能接着学。" : A.sync === "error" ? "云端同步暂时失败，进度先存在本机，恢复后自动补传。" : "进度保存在这台设备的浏览器里，建议偶尔复制一份备份。";
}
function num(v){ return v != null && isFinite(+v) ? +v : undefined; }
function importData(d){
  var now = Date.now(), n = 0;
  Object.keys(d.srs || {}).forEach(function(id){
    var v = d.srs[id], o = {id:id, t:now}; if (!v || typeof v !== "object") return;
    ["s","i","e","r","l","d","k","f","ls"].forEach(function(k){ var x = num(v[k]); if (x !== undefined) o[k] = x; });
    A.S[id] = o; A.Cloud.put("srs", id, o); n++;
  });
  Object.keys(d.days || {}).forEach(function(k){
    var v = d.days[k]; if (!v || !/^\d{4}-\d\d-\d\d$/.test(k)) return;
    A.days[k] = {id:k, n:num(v.n) || 0, ok:num(v.ok) || 0, nw:num(v.nw) || 0, t:now}; A.Cloud.put("days", k, A.days[k]);
  });
  Object.keys(d.mine || {}).forEach(function(k){
    var v = d.mine[k]; if (!v || typeof v !== "object" || !/^mine-[a-z0-9]+$/.test(k)) return;
    var o = {id:k, t:now, c0:num(v.c0) || now, del:num(v.del) || 0};
    ["w","zh","p","ex","us","n","pos"].forEach(function(f){ o[f] = String(v[f] == null ? "" : v[f]).slice(0, 300); });
    if (!o.w) return; A.mine[k] = o; A.Cloud.put("mine", k, o);
  });
  A.LS.set("srs", A.S); A.LS.set("days", A.days); A.LS.set("mine", A.mine); A.buildWords();
  return n;
}

function bind(){
  document.querySelectorAll("#nav button").forEach(function(b){ b.onclick = function(){ if (location.hash === "#" + b.dataset.v) route(); else location.hash = "#" + b.dataset.v; }; });
  window.addEventListener("hashchange", route);
  $("fScene").innerHTML = '<option value="">全部场景</option>' + A.SCN.map(function(s){ return '<option value="' + s[0] + '">' + esc(s[1]) + '</option>'; }).join("");
  $("q").addEventListener("input", function(){ renderWords(true); });
  $("fScene").onchange = $("fStatus").onchange = function(){ renderWords(true); };
  $("more").onclick = function(){ wLimit += 80; renderWords(false); };
  $("onbOk").onclick = function(){ A.set.seen = true; A.saveSet(); renderOnb(); };
  $("wl").addEventListener("click", function(e){
    var b = e.target.closest("[data-act]"), li = b && b.closest("li"); if (!li) return;
    var id = li.dataset.id, w = A.byId[id], a = b.dataset.act; if (!w) return;
    if (a === "say") { A.Speech.say(w.w); return; }
    if (a === "now") { A.Study.q.splice(A.Study.pos, 0, {id:id, k:"intro"}); A.Study.show(); location.hash = "#learn"; return; }
    if (a === "star") A.toast(A.star(id) ? "已收藏" : "已取消收藏");
    else if (a === "open") open = open === id ? null : id;
    else if (a === "kill") { A.kill(id, 1); A.toast("已斩掉，学习时不再出现"); }
    else if (a === "unkill") { A.kill(id, 0); A.toast("已恢复"); }
    else if (a === "reset") { A.reset(id); A.toast("已重置为未学"); }
    else if (a === "del") { A.mine[id].del = 1; A.saveMine(id); open = null; A.toast("已删除"); renderWords(false); A.emit("progress"); return; }
    li.outerHTML = rowHtml(w);
    if (a !== "open") A.emit("progress");
  });
  $("addForm").addEventListener("submit", function(e){
    e.preventDefault();
    var w = $("aW").value.trim(), zh = $("aZh").value.trim();
    if (!w) return;
    if (!zh) { $("aMsg").textContent = A.AI.s ? "填上中文释义，或点“让 Claude 补全”" : "填上中文释义再保存"; return; }
    var id = "mine-" + Date.now().toString(36);
    A.mine[id] = {id:id, w:w, zh:zh, p:$("aP").value.trim().replace(/^\/|\/$/g, ""), ex:$("aEx").value.trim(), us:$("aUs").value.trim(), n:$("aN").value.trim(), pos:posTmp, c0:Date.now()};
    A.saveMine(id); posTmp = "";
    ["aW","aZh","aP","aEx","aUs","aN"].forEach(function(i){ $(i).value = ""; });
    $("aMsg").textContent = "已保存，会优先排进新词";
    renderWords(false); A.emit("progress");
  });
  $("aAi").onclick = function(){
    var w = $("aW").value.trim(), btn = this;
    if (!w) { $("aMsg").textContent = "先输入英文"; return; }
    btn.disabled = true; $("aMsg").textContent = "Claude 正在补全……";
    A.AI.fill(w).then(function(r){
      if (!r || typeof r !== "object") throw new Error("bad");
      [["aZh","zh"],["aP","p"],["aEx","ex"],["aUs","us"],["aN","n"]].forEach(function(p){ if (!$(p[0]).value.trim() && r[p[1]]) $(p[0]).value = String(r[p[1]]).replace(/^\/|\/$/g, ""); });
      posTmp = String(r.pos || "").slice(0, 12);
      $("aMsg").textContent = "补全好了，检查一下再保存";
    }).catch(function(e){
      var c = e && e.code;
      $("aMsg").textContent = c === "rate_limited" ? "请求太频繁，稍后再试" : "没能补全，可以手动填写";
      if (c === "not_granted") { A.AI.s = null; btn.hidden = true; }
    }).then(function(){ btn.disabled = false; });
  };
  $("pAuto").onchange = function(){ A.set.auto = this.checked; A.saveSet(); };
  $("pRate").onchange = function(){ A.set.rate = +this.value; A.saveSet(); };
  $("pVoice").onchange = function(){ A.set.voice = this.value; A.saveSet(); A.Speech.pick(); };
  $("pTest").onclick = function(){ A.Speech.say("Mind the gap, please. Could I have an off-peak return to Brighton?"); };
  $("pExport").onclick = function(){
    var data = JSON.stringify({v:1, at:Date.now(), srs:A.S, days:A.days, mine:A.mine, set:A.set});
    $("pIo").value = data;
    var done = function(){ A.toast("备份已复制到剪贴板"); }, fail = function(){ $("pIo").select(); A.toast("已放进下方文本框，手动复制即可"); };
    try { navigator.clipboard.writeText(data).then(done, fail); } catch(e){ fail(); }
  };
  $("pImport").onclick = function(){
    var t = $("pIo").value.trim(), d;
    if (!t) { A.toast("先把备份粘贴到下方文本框"); return; }
    try { d = JSON.parse(t); } catch(e){ d = null; }
    if (!d || typeof d !== "object" || typeof d.srs !== "object") { A.toast("备份格式不对"); return; }
    var n = importData(d);
    if (d.set && typeof d.set === "object") { var s = Object.assign({}, A.DEF); ["profile","level","daily","scenes","mode","auto","voice","rate","seen"].forEach(function(k){ if (d.set[k] != null) s[k] = d.set[k]; }); if (!Array.isArray(s.scenes) || !s.scenes.length) s.scenes = A.DEF.scenes.slice(); A.set = s; A.saveSet(); }
    A.Study.build(0); renderPrefs(); renderOnb(); A.emit("progress"); A.toast("已导入 " + n + " 个词的进度");
  };
  $("pReset").onclick = function(){
    var b = this;
    if (Date.now() - resetArm > 4000) { resetArm = Date.now(); b.textContent = "再点一次确认清空"; setTimeout(function(){ b.textContent = "清空学习进度"; }, 4000); return; }
    resetArm = 0; b.textContent = "清空学习进度";
    var now = Date.now();
    Object.keys(A.S).forEach(function(id){ A.S[id] = {id:id, s:0, k:0, f:0, t:now}; A.Cloud.put("srs", id, A.S[id]); });
    A.LS.set("srs", A.S); A.Study.build(0); A.emit("progress"); A.toast("学习进度已清空（练习日历保留）");
  };
}

function boot(data){
  bind();
  A.on(function(w){
    header();
    if (w === "cloud") { A.Study.rebuildIfFresh(); renderOnb(); }
    if (w === "ai") $("aAi").hidden = !A.AI.s;
    if (w === "voices" && !$("v-prefs").hidden) voices();
    if ((w === "sync" || w === "cloud") && !$("v-prefs").hidden) renderPrefs();
    if ((w === "progress" || w === "cloud") && !$("v-words").hidden) renderWords(false);
    if ((w === "progress" || w === "cloud") && !$("v-stats").hidden) renderStats();
  });
  A.Study.init(data && data.study);
  renderOnb(); header(); route();
  var H = window.claude && window.claude.hot;
  if (H && H.snapshot) H.snapshot(function(){ return {study:A.Study.snapshot()}; });
  A.Speech.init(); A.AI.init(); A.Cloud.init();
  // 独立网页版（不在 claude.ai 里打开时）：离线缓存，并在“设置”里提示怎么装到主屏幕
  var web = !/claude|anthropic/i.test(location.hostname) && !(window.claude && window.claude.use) && (location.protocol === "https:" || /^(localhost|127\.0\.0\.1)$/.test(location.hostname));
  var installed = (window.matchMedia && matchMedia("(display-mode: standalone)").matches) || navigator.standalone === true;
  $("pInstall").hidden = !web || installed;
  if (web && "serviceWorker" in navigator) { try { navigator.serviceWorker.register("sw.js").catch(function(){}); } catch(e){} }
}
var H = window.claude && window.claude.hot;
if (H && H.ready) H.ready(boot); else boot((H && H.data) || {});
})();
