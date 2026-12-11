// 数据、存储（本机＋云端同步）、间隔复习算法、发音、AI 辅助
(function(){
"use strict";
var DAY = 864e5;
var SCN = [["home","租房居家"],["cook","下厨食材"],["clothes","穿衣洗衣"],["shop","购物超市"],["food","吃喝酒馆"],["transport","英国出行"],["drive","开车自驾"],["euro","欧陆旅行"],["health","看病药店"],["money","银行缴费"],["admin","证件办事"],["tech","手机网络"],["work","工作学习"],["fun","休闲娱乐"],["fest","节日习俗"],["talk","英式口语"],["weather","天气时间"],["sign","告示应急"],["mine","我的生词"]];
var PROFILES = {
  uk:{n:"在英国生活／留学", o:["home","shop","transport","food","talk","tech","health","money","admin","cook","sign","work","clothes","fun","weather","drive","fest","euro"]},
  eu:{n:"常去欧陆旅行", o:["euro","transport","food","shop","talk","sign","drive","tech","weather","health","fest","fun","money","clothes","home","cook","admin","work"]},
  both:{n:"两边都有", o:["home","euro","shop","food","transport","talk","tech","sign","health","money","cook","drive","admin","clothes","work","fun","fest","weather"]}
};
var DEF = {profile:"uk", level:2, daily:10, scenes:SCN.map(function(s){return s[0]}).filter(function(c){return c!=="mine"}), mode:"mix", auto:true, voice:"", rate:0.9, seen:false, t:0};
// 第一版就有的场景。设置里没有 known 的是老用户，后来新加的场景要自动替他们勾上
var OLD_SCN = ["home","shop","food","transport","euro","health","money","admin","work","talk","weather"];
function fixScenes(s){
  var all = DEF.scenes, known = Array.isArray(s.known) ? s.known : OLD_SCN;
  var sc = (Array.isArray(s.scenes) ? s.scenes : all).filter(function(c){ return all.indexOf(c) >= 0; });
  if (!sc.length) sc = all.slice();
  all.forEach(function(c){ if (known.indexOf(c) < 0 && sc.indexOf(c) < 0) sc.push(c); });
  s.scenes = sc;
  s.known = all.slice();
  return s;
}

function esc(s){ return String(s == null ? "" : s).replace(/[&<>"']/g, function(c){ return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]; }); }
function slug(s){ return String(s).toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"") || "x"; }
function today(){ var d = new Date(); return Math.floor((d.getTime() - d.getTimezoneOffset()*6e4)/DAY); }
function dkey(n){ var d = new Date(n*DAY); return d.getUTCFullYear()+"-"+String(d.getUTCMonth()+1).padStart(2,"0")+"-"+String(d.getUTCDate()).padStart(2,"0"); }
function hash(s){ var h = 7; for (var i=0;i<s.length;i++) h = (h*31 + s.charCodeAt(i)) >>> 0; return h; }
function shuffle(a){ for (var i=a.length-1;i>0;i--){ var j=Math.floor(Math.random()*(i+1)); var t=a[i]; a[i]=a[j]; a[j]=t; } return a; }
function clone(o){ return JSON.parse(JSON.stringify(o)); }

var LS = {
  get: function(k,d){ try { var v = localStorage.getItem("ukvocab:"+k); return v ? JSON.parse(v) : d; } catch(e){ return d; } },
  set: function(k,v){ try { localStorage.setItem("ukvocab:"+k, JSON.stringify(v)); } catch(e){} }
};

var A = window.App = {
  SCN:SCN, NAME:Object.fromEntries(SCN), PROFILES:PROFILES, DEF:DEF,
  LEVELS:[[1,"基础"],[2,"中级"],[3,"进阶"]],
  MODES:[["mix","混合（推荐）"],["flash","卡片自评"],["choice","选择题"],["spell","拼写"],["listen","听音"]],
  DAILY:[5,10,15,20,30],
  esc:esc, slug:slug, today:today, dkey:dkey, hash:hash, shuffle:shuffle, fixScenes:fixScenes,
  words:[], byId:{}, S:{}, days:{}, mine:{}, set:Object.assign({}, DEF), sync:"local", subs:[],
  on: function(f){ this.subs.push(f); },
  emit: function(w){ this.subs.forEach(function(f){ try { f(w); } catch(e){ console.error(e); } }); }
};

A.buildWords = function(){
  var list = [], by = {};
  V.forEach(function(w,i){ var id = w.c+"-"+slug(w.w); if (by[id]) return; var o = Object.assign({}, w, {id:id, o:i}); list.push(o); by[id] = o; });
  Object.keys(A.mine).forEach(function(k){ var m = A.mine[k]; if (!m || m.del) return;
    var o = {c:"mine", w:m.w, p:m.p||"", pos:m.pos||"", zh:m.zh||"", ex:m.ex||"", us:m.us||"", n:m.n||"", lv:1, id:m.id, o:1e6+(m.c0||0), mine:true};
    list.push(o); by[o.id] = o; });
  A.words = list; A.byId = by;
};

A.LS = LS;
A.S = LS.get("srs", {}); A.days = LS.get("days", {}); A.mine = LS.get("mine", {});
A.set = fixScenes(Object.assign({}, DEF, LS.get("set", {})));
A.buildWords();

// ---------- 存储 ----------
A.saveState = function(id){ var st = A.S[id]; st.id = id; st.t = Date.now(); LS.set("srs", A.S); Cloud.put("srs", id, st); };
A.saveSet = function(){ A.set.t = Date.now(); LS.set("set", A.set); Cloud.put("meta", "settings", Object.assign({}, A.set, {id:"settings"})); A.emit("set"); };
A.dayRec = function(){ var k = dkey(today()); return A.days[k] || (A.days[k] = {id:k, n:0, ok:0, nw:0, t:0}); };
A.saveDay = function(){ var r = A.dayRec(); r.t = Date.now(); LS.set("days", A.days); Cloud.put("days", r.id, r); };
A.saveMine = function(id){ var m = A.mine[id]; m.t = Date.now(); LS.set("mine", A.mine); Cloud.put("mine", id, m); A.buildWords(); };

function merge(local, remote, col, push){
  var rmap = {};
  remote.forEach(function(r){ rmap[r.id] = r; if (!local[r.id] || (r.t||0) > (local[r.id].t||0)) local[r.id] = r; });
  Object.keys(local).forEach(function(id){ var r = rmap[id]; if ((local[id].t||0) > ((r && r.t) || 0)) push.push([col, id, local[id]]); });
}

var Cloud = A.Cloud = {
  db:null, base:"", q:new Map(), busy:false, fails:0,
  init: async function(){
    if (!window.claude || !window.claude.use) { A.sync = "local"; A.emit("sync"); return; }
    try {
      var got = await Promise.all([window.claude.use("db"), window.claude.use("user")]);
      var db = got[0], user = got[1];
      if (!db || !user) { A.sync = "local"; A.emit("sync"); return; }
      var uid = await user.id();
      if (!uid) { A.sync = "local"; A.emit("sync"); return; }
      this.base = "data/users/" + uid + "/lists/";
      var self = this, timer;
      var snaps = await Promise.race([
        Promise.all(["srs","days","mine","meta"].map(function(c){ return db.collection(self.base + c).get(); })),
        new Promise(function(_, rej){ timer = setTimeout(function(){ rej(new Error("timeout")); }, 10000); })
      ]);
      clearTimeout(timer);
      var fresh = snaps.every(function(s){ return !(s.metadata && s.metadata.fromCache); });
      var docs = function(s){ return (s.docs || []).map(function(d){ var v = Object.assign({}, d.data() || {}); v.id = v.id || d.id; return v; }); };
      var push = [];
      merge(A.S, docs(snaps[0]), "srs", push);
      merge(A.days, docs(snaps[1]), "days", push);
      merge(A.mine, docs(snaps[2]), "mine", push);
      var ms = docs(snaps[3]).filter(function(d){ return d.id === "settings"; })[0];
      if (ms && (ms.t||0) > (A.set.t||0)) { A.set = fixScenes(Object.assign({}, DEF, ms)); delete A.set.id; }
      else if (A.set.t && (!ms || A.set.t > (ms.t||0))) push.push(["meta", "settings", Object.assign({}, A.set, {id:"settings"})]);
      LS.set("srs", A.S); LS.set("days", A.days); LS.set("mine", A.mine); LS.set("set", A.set);
      A.buildWords();
      this.db = db; A.sync = "cloud";
      if (fresh) push.forEach(function(p){ self.put(p[0], p[1], p[2]); });
      A.emit("cloud");
    } catch(e) { console.warn("cloud", e); this.db = null; A.sync = "local"; A.emit("sync"); }
  },
  put: function(col, id, data){ if (!this.db) return; this.q.set(col + "/" + id, [col, id, clone(data)]); this.fails = 0; this.pump(); },
  pump: async function(){
    if (this.busy || !this.db) return;
    this.busy = true;
    while (this.q.size) {
      var first = this.q.entries().next().value, k = first[0], it = first[1];
      this.q.delete(k);
      try {
        await this.db.collection(this.base + it[0]).doc(it[1]).set(it[2]);
        if (A.sync !== "cloud") { A.sync = "cloud"; A.emit("sync"); }
      } catch(e) {
        console.warn("write", e);
        if (!this.q.has(k)) this.q.set(k, it);
        this.busy = false; A.sync = "error"; A.emit("sync");
        if (++this.fails < 4) { var self = this; setTimeout(function(){ self.pump(); }, 15000); }
        return;
      }
    }
    this.busy = false;
  }
};

// ---------- 间隔复习 ----------
A.isNew = function(st){ return !st || (!st.k && !st.s); };
A.isMaster = function(st){ return !!st && !st.k && st.s === 2 && (st.i||0) >= 21; };
A.status = function(id){ var st = A.S[id]; if (st && st.k) return "known"; if (A.isNew(st)) return "new"; return A.isMaster(st) ? "master" : "learn"; };

A.introduce = function(id){
  var old = A.S[id] || {};
  A.S[id] = {s:1, i:0, e:2.5, r:0, l:0, d:today(), k:0, f:old.f||0, ls:Date.now()};
  A.saveState(id);
  var r = A.dayRec(); r.nw++; A.saveDay();
};
A.kill = function(id, on){ var st = Object.assign({s:0}, A.S[id]); st.k = on ? 1 : 0; A.S[id] = st; A.saveState(id); };
A.reset = function(id){ var st = A.S[id] || {}; A.S[id] = {s:0, k:0, f:st.f||0}; A.saveState(id); };
A.star = function(id){ var st = Object.assign({s:0}, A.S[id]); st.f = st.f ? 0 : 1; A.S[id] = st; A.saveState(id); return st.f; };

// q: 1 忘了 2 模糊 3 记得 4 简单；返回 >0 表示本轮几张之后再出一次
A.grade = function(id, q, kind){
  var t0 = today(), st = Object.assign({e:2.5, r:0, l:0, i:0}, A.S[id]), again = 0;
  if (kind !== "review") {
    if (q === 1) { st.s = 1; st.i = 0; st.d = t0; again = 3; }
    else { st.s = 2; st.r = (st.r||0) + 1; st.i = q === 4 ? 4 : 1; st.d = t0 + st.i; }
  } else {
    var i = Math.max(1, st.i||1), e = st.e || 2.5;
    if (q === 1) { st.l = (st.l||0) + 1; st.e = Math.max(1.3, +(e - 0.2).toFixed(2)); st.s = 1; st.i = 0; st.d = t0; again = 3; }
    else {
      if (q === 2) { i = Math.max(1, Math.round(i*1.2)); e = Math.max(1.3, e - 0.15); }
      else if (q === 3) i = Math.max(i + 1, Math.round(i*e));
      else { i = Math.max(i + 2, Math.round(i*e*1.3)); e = Math.min(3, e + 0.15); }
      if (i >= 7) i = Math.round(i*(0.95 + Math.random()*0.1));
      st.i = Math.min(i, 365); st.e = +e.toFixed(2); st.r = (st.r||0) + 1; st.s = 2; st.d = t0 + st.i;
    }
  }
  st.ls = Date.now(); A.S[id] = st; A.saveState(id);
  var r = A.dayRec(); r.n++; if (q > 1) r.ok++; A.saveDay();
  return again;
};
A.fmtI = function(d){ return d < 30 ? d + "天" : d < 365 ? Math.round(d/30) + "个月" : "1年"; };
A.preview = function(id, kind){
  if (kind !== "review") return ["再练一次", "明天", "明天", "4天后"];
  var st = A.S[id] || {}, i = Math.max(1, st.i||1), e = st.e || 2.5;
  return ["再练一次", A.fmtI(Math.max(1, Math.round(i*1.2))), A.fmtI(Math.max(i+1, Math.round(i*e))), A.fmtI(Math.max(i+2, Math.round(i*e*1.3)))];
};

A.pickNew = function(n, exclude){
  if (n <= 0) return [];
  var ex = exclude || new Set(), L = A.set.level, pools = {}, out = [];
  var order = (PROFILES[A.set.profile] || PROFILES.uk).o.filter(function(c){ return A.set.scenes.indexOf(c) >= 0; });
  A.words.forEach(function(w){ if (!A.isNew(A.S[w.id]) || ex.has(w.id)) return; (pools[w.c] = pools[w.c] || []).push(w); });
  Object.keys(pools).forEach(function(c){ pools[c].sort(function(a,b){ return Math.abs(a.lv-L) - Math.abs(b.lv-L) || a.lv - b.lv || a.o - b.o; }); });
  (pools.mine || []).forEach(function(w){ if (out.length < n) out.push(w.id); });
  // 排在前三的重点场景约占六成新词；其余场景每天从不同位置开始轮流出词，所以每个场景隔几天都会轮到
  var head = order.slice(0, 3), tail = order.slice(3), at = [0, 0];
  var step = Math.max(1, Math.floor(n * 2 / 5)), r = tail.length ? (today() * step) % tail.length : 0;
  tail = tail.slice(r).concat(tail.slice(0, r));
  var from = function(list, side){
    for (var k = 0; k < list.length; k++) {
      var i = (at[side] + k) % list.length, w = pools[list[i]] && pools[list[i]].shift();
      if (w) { at[side] = (i + 1) % list.length; out.push(w.id); return true; }
    }
    return false;
  };
  for (var slot = 0; out.length < n; slot++) {
    var ok = slot % 5 % 2 === 0 ? from(head, 0) || from(tail, 1) : from(tail, 1) || from(head, 0);
    if (!ok) break;
  }
  return out;
};
A.dueList = function(){
  var t0 = today(), learn = [], due = [];
  A.words.forEach(function(w){ var st = A.S[w.id]; if (!st || st.k || !st.s) return; if (st.s === 1) learn.push(w.id); else if ((st.d||0) <= t0) due.push([w.id, st.d||0]); });
  due.sort(function(a,b){ return a[1] - b[1]; });
  return {learn:learn, due:due.map(function(x){ return x[0]; })};
};
A.newLeft = function(){ return Math.max(0, A.set.daily - (A.dayRec().nw||0)); };
A.streak = function(){ var t = today(), n = 0; if (!(A.days[dkey(t)]||{}).n) t--; while ((A.days[dkey(t)]||{}).n) { n++; t--; } return n; };

// ---------- 例句、拼写判定、干扰项 ----------
A.findRe = function(w){
  var base = w.replace(/[?!.]+$/, "").trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/[\s-]+/g, "[\\s-]+");
  if (/[a-z]y$/i.test(base)) base = base.slice(0, -1) + "(?:y|ies|ied)";
  return new RegExp("(^|[^A-Za-z])(" + base + "(?:s|es|d|ed|ing)?)(?=$|[^A-Za-z])", "i");
};
A.markEx = function(ex, w){ var m = ex.match(A.findRe(w)); if (!m) return esc(ex); var i = m.index + m[1].length; return esc(ex.slice(0,i)) + "<mark>" + esc(m[2]) + "</mark>" + esc(ex.slice(i + m[2].length)); };
A.blankEx = function(ex, w){ var m = ex.match(A.findRe(w)); if (!m) return ""; var i = m.index + m[1].length; return esc(ex.slice(0,i)) + "<b>＿＿＿</b>" + esc(ex.slice(i + m[2].length)); };
A.norm = function(s){ return String(s).toLowerCase().replace(/[’‘]/g, "'").replace(/[-–—/]/g, " ").replace(/[?!.,]/g, "").replace(/\s+/g, " ").trim(); };
function lev(a, b){ var d = [], i, j; for (i = 0; i <= a.length; i++) d[i] = [i]; for (j = 0; j <= b.length; j++) d[0][j] = j;
  for (i = 1; i <= a.length; i++) for (j = 1; j <= b.length; j++) d[i][j] = Math.min(d[i-1][j] + 1, d[i][j-1] + 1, d[i-1][j-1] + (a[i-1] === b[j-1] ? 0 : 1));
  return d[a.length][b.length]; }
// 套不进上面规则的英美拼法差异，按整词替换
var SPELL = {pyjamas:"pajamas", chilli:"chili", grey:"gray", tyre:"tire", tyres:"tires", cheque:"check", cheques:"checks", instalment:"installment", instalments:"installments",
  programme:"program", programmes:"programs", storey:"story", maths:"math", aluminium:"aluminum", kerb:"curb", jewellery:"jewelry", mum:"mom", cosy:"cozy", draught:"draft", plough:"plow", sceptical:"skeptical", manoeuvre:"maneuver"};
A.usVariants = function(w){
  var n = A.norm(w), out = new Set();
  [[/our\b/g,"or"],[/our(?=[a-z])/g,"or"],[/tre\b/g,"ter"],[/ence\b/g,"ense"],[/ll(ed|ing)\b/g,"l$1"],[/ise\b/g,"ize"],[/yse\b/g,"yze"],[/ogue\b/g,"og"],[/oul/g,"ol"]].forEach(function(r){ var v = n.replace(r[0], r[1]); if (v !== n) out.add(v); });
  var sw = n.split(" ").map(function(x){ return SPELL[x] || x; }).join(" ");
  if (sw !== n) out.add(sw);
  return out;
};
A.check = function(input, w){
  var a = A.norm(input), t = A.norm(w.w), t2 = t.replace(/^(the|a|an) /, "");
  if (!a) return "empty";
  if (a === t || a === t2) return "ok";
  if (A.usVariants(w.w).has(a)) return "usspell";
  var us = (w.us||"").split("/").map(function(s){ return A.norm(s.replace(/（.*?）/g, "")); }).filter(Boolean);
  if (us.indexOf(a) >= 0) return "usword";
  if (t.length >= 5 && (lev(a, t) === 1 || lev(a, t2) === 1)) return "typo";
  return "no";
};
A.distract = function(w, field, n){
  var same = A.words.filter(function(x){ return x.c === w.c && x.id !== w.id && x[field] !== w[field]; });
  var pool = same.length >= n ? same : A.words.filter(function(x){ return x.id !== w.id && x[field] !== w[field]; });
  var seen = new Set([w[field]]), out = [];
  shuffle(pool.slice()).some(function(x){ if (!seen.has(x[field])) { seen.add(x[field]); out.push(x); } return out.length >= n; });
  return out;
};

// ---------- 发音 ----------
var Speech = A.Speech = {
  list:[], v:null, tts:null,
  init: function(){
    var ss = window.speechSynthesis, self = this;
    if (ss) {
      var load = function(){ try { self.list = ss.getVoices().filter(function(v){ return /^en([-_]|$)/i.test(v.lang); }); } catch(e){} self.pick(); A.emit("voices"); };
      load();
      try { ss.addEventListener("voiceschanged", load); } catch(e){ ss.onvoiceschanged = load; }
    }
    if (window.claude && window.claude.use) window.claude.use("tts").then(function(t){ self.tts = t; A.emit("voices"); }).catch(function(){});
  },
  gb: function(){ return this.list.filter(function(v){ return /en[-_]GB/i.test(v.lang); }); },
  pick: function(){
    var g = this.gb();
    this.v = this.list.filter(function(v){ return v.name === A.set.voice; })[0]
      || g.filter(function(v){ return /Daniel|Serena|Kate|Arthur|Martha|Sonia|Libby|Ryan|Hazel|George|Google UK/i.test(v.name); })[0]
      || g[0] || this.list[0] || null;
  },
  ok: function(){ return !!window.speechSynthesis || !!this.tts; },
  say: function(text){
    var ss = window.speechSynthesis;
    if (ss && (this.list.length || !this.tts)) {
      try { ss.cancel(); var u = new SpeechSynthesisUtterance(text); u.lang = this.v ? this.v.lang : "en-GB"; if (this.v) u.voice = this.v; u.rate = A.set.rate || 0.9; ss.speak(u); return; } catch(e){}
    }
    if (this.tts) this.tts.speak(text, {language:"en", rate:A.set.rate || 0.9}).catch(function(){});
  }
};

// ---------- Claude 辅助 ----------
A.AI = {
  s:null,
  init: function(){ var self = this; if (window.claude && window.claude.use) window.claude.use("sample").then(function(s){ self.s = s; A.emit("ai"); }).catch(function(){}); },
  fill: function(word){
    return this.s.json("你是英式英语老师，学生是在英国生活、常去欧洲大陆的中国人。请解释这个英文单词或短语：「" + word + "」。只返回一个JSON对象，字段：p（英式IPA音标，不带斜杠）、pos（词性缩写，如n. v. adj. phr.）、zh（简短中文释义，20字以内）、ex（一个英国或欧陆日常场景的自然英文例句）、us（美式英语的对应说法，没有就空字符串）、n（一句中文用法或文化提示，没有就空字符串）。");
  },
  explain: function(w, onText){
    return this.s("你是英式英语老师，学生是在英国生活、常去欧洲大陆的中国人。用简体中文讲解「" + w.w + "」（" + w.zh + "）的地道用法：先给两个新的英国或欧陆日常例句，每句后附中文翻译；再列两三个常见搭配；最后用一句话说明它和美式说法或易混词的区别。总共不超过180字，纯文本，不要用Markdown符号。", {onText:function(o){ onText(o.text); }}).then(function(r){ return r.text; });
  }
};

A.toast = function(msg){ var t = document.getElementById("toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(A._tt); A._tt = setTimeout(function(){ t.classList.remove("on"); }, 2400); };
A.ICON = {
  say:'<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M4 9.5v5h3.5L12 19V5L7.5 9.5H4z" fill="currentColor"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18 6a8.5 8.5 0 0 1 0 12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
  star:'<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" fill="currentColor"/></svg>',
  starO:'<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>'
};
})();
