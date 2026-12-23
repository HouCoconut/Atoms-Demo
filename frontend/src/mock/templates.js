/**
 * Mock 生成产物（自包含 HTML）。
 * 真实后端接入后，这些模板只作为 Alex 的脚手架参考，不再由前端渲染。
 */

export function todoHtml({ dark = false, fixed = false, repaired = false } = {}) {
  const c = dark
    ? { bg: '#0f1115', panel: '#171a21', line: '#262b36', text: '#e8ebf2', sub: '#8b93a5', accent: '#a78bfa', accentSoft: 'rgba(167,139,250,.16)', done: '#4b5263' }
    : { bg: '#f6f7f9', panel: '#ffffff', line: '#e6e8ee', text: '#14161b', sub: '#6b7280', accent: '#4f46e5', accentSoft: 'rgba(79,70,229,.10)', done: '#9ca3af' }
  const shell = fixed
    ? '.composer{position:fixed;left:0;right:0;bottom:0;background:' + c.panel + ';border-top:1px solid ' + c.line + ';padding:14px 20px;display:flex;gap:10px}body{padding-bottom:96px}.wrap{max-width:560px;margin:0 auto;padding:28px 20px 0}'
    : '.composer{display:flex;gap:10px;margin-top:16px}.wrap{max-width:560px;margin:0 auto;padding:40px 20px}'
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${dark ? '极简待办 · 暗色' : '极简待办'}</title>
<style>
*{box-sizing:border-box}body{margin:0;background:${c.bg};color:${c.text};font-family:ui-sans-serif,system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
${shell}
h1{font-size:26px;margin:0 0 4px;letter-spacing:-.02em}.sub{color:${c.sub};font-size:13px;margin-bottom:22px}
.input{flex:1;height:44px;border-radius:10px;border:1px solid ${c.line};background:${c.panel};color:${c.text};padding:0 14px;font-size:14px;outline:none}
.input:focus{border-color:${c.accent};box-shadow:0 0 0 3px ${c.accentSoft}}
.add{height:44px;padding:0 18px;border-radius:10px;border:none;background:${c.accent};color:#fff;font-size:14px;font-weight:600;cursor:pointer}
.add:active{transform:translateY(1px)}
.tabs{display:flex;gap:6px;margin:18px 0 10px}.tab{border:none;background:transparent;color:${c.sub};font-size:13px;padding:6px 10px;border-radius:8px;cursor:pointer}
.tab.on{background:${c.accentSoft};color:${c.accent};font-weight:600}
.list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.item{display:flex;align-items:center;gap:12px;background:${c.panel};border:1px solid ${c.line};border-radius:12px;padding:12px 14px;transition:.15s}
.item:hover{border-color:${c.accent}}
.check{width:18px;height:18px;border-radius:50%;border:1.5px solid ${c.sub};background:transparent;cursor:pointer;flex:none;display:grid;place-items:center;padding:0}
.item.done .check{background:${c.accent};border-color:${c.accent}}
.item.done .check::after{content:"";width:5px;height:9px;border:solid #fff;border-width:0 2px 2px 0;transform:rotate(45deg) translate(-1px,-1px)}
.txt{flex:1;font-size:14px;line-height:1.45;word-break:break-word}
.item.done .txt{color:${c.done};text-decoration:line-through}
.del{border:none;background:transparent;color:${c.sub};cursor:pointer;font-size:16px;opacity:0;transition:.15s}
.item:hover .del{opacity:1}.del:hover{color:#ef4444}
.empty{text-align:center;color:${c.sub};font-size:13px;padding:34px 0;border:1px dashed ${c.line};border-radius:12px}
.meta{margin-top:16px;display:flex;justify-content:space-between;color:${c.sub};font-size:12px}
</style></head><body>
<div class="wrap">
  <h1>今日待办</h1>
  <div class="sub">${repaired ? '已自动修复并恢复运行 · ' : ''}专注当下最重要的 3 件事</div>
  <div class="tabs" id="tabs"></div>
  <div class="list" id="list"></div>
  <div class="meta"><span id="left">0 项待完成</span><span>${dark ? 'Dark' : 'Light'} · ${fixed ? '输入框固定底部' : '标准布局'}</span></div>
  <div class="composer">
    <input id="inp" class="input" placeholder="添加一项任务，回车确认" />
    <button class="add" id="btn">添加</button>
  </div>
</div>
<script>
(function(){
  var todos = [
    {id:1, text:'整理本周项目进度', done:false},
    {id:2, text:'回复合作方邮件', done:true},
    {id:3, text:'预订周五会议室', done:false}
  ];
  var filter = 'all';
  var list = document.getElementById('list');
  var tabsEl = document.getElementById('tabs');
  function render(){
    var arr = todos.filter(function(t){ return filter==='all' || (filter==='todo' && !t.done) || (filter==='done' && t.done); });
    tabsEl.innerHTML = '';
    [['all','全部'],['todo','进行中'],['done','已完成']].forEach(function(f){
      var b=document.createElement('button'); b.className='tab'+(filter===f[0]?' on':''); b.textContent=f[1];
      b.onclick=function(){ filter=f[0]; render(); }; tabsEl.appendChild(b);
    });
    list.innerHTML = '';
    if(!arr.length){
      var e=document.createElement('div'); e.className='empty'; e.textContent='这里还没有任务，添加一个吧'; list.appendChild(e);
    }
    arr.forEach(function(t){
      var li=document.createElement('li'); li.className='item'+(t.done?' done':'');
      var ck=document.createElement('button'); ck.className='check'; ck.setAttribute('aria-label','toggle');
      ck.onclick=function(){ t.done=!t.done; render(); };
      var sp=document.createElement('span'); sp.className='txt'; sp.textContent=t.text;
      var dl=document.createElement('button'); dl.className='del'; dl.textContent='×';
      dl.onclick=function(){ todos=todos.filter(function(x){return x.id!==t.id;}); render(); };
      li.appendChild(ck); li.appendChild(sp); li.appendChild(dl); list.appendChild(li);
    });
    document.getElementById('left').textContent = todos.filter(function(t){return !t.done;}).length + ' 项待完成';
  }
  function add(){
    var inp=document.getElementById('inp'); var v=inp.value.trim(); if(!v) return;
    todos.push({id:Date.now(), text:v, done:false}); inp.value=''; render();
  }
  document.getElementById('btn').onclick=add;
  document.getElementById('inp').addEventListener('keydown', function(e){ if(e.key==='Enter') add(); });
  render();
})();
</script></body></html>`
}

export function landingHtml() {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flux · 让数据流动起来</title>
<style>
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#0b0d12;color:#e9ecf3;font-family:ui-sans-serif,system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:0 24px}
nav{display:flex;align-items:center;justify-content:space-between;padding:22px 0}
.logo{display:flex;align-items:center;gap:8px;font-weight:700;letter-spacing:-.01em}
.logo i{width:20px;height:20px;border-radius:6px;background:linear-gradient(135deg,#8b7cff,#4ade80);display:block}
nav a{color:#9aa3b5;text-decoration:none;font-size:13px;margin-left:22px}
.btn{border:none;border-radius:10px;padding:11px 20px;font-size:14px;cursor:pointer;font-weight:600}
.btn.p{background:#8b7cff;color:#fff}.btn.g{background:rgba(255,255,255,.06);color:#e9ecf3;border:1px solid rgba(255,255,255,.12)}
.hero{padding:70px 0 40px;text-align:center}
.badge{display:inline-block;font-size:12px;color:#b9b2ff;background:rgba(139,124,255,.12);border:1px solid rgba(139,124,255,.3);border-radius:999px;padding:5px 12px;margin-bottom:22px}
h1{font-size:46px;line-height:1.12;letter-spacing:-.03em;margin:0 0 18px}h1 span{background:linear-gradient(90deg,#a99dff,#7ee7a8);-webkit-background-clip:text;background-clip:text;color:transparent}
.lead{color:#9aa3b5;font-size:16px;line-height:1.7;max-width:560px;margin:0 auto 28px}
.cta{display:flex;gap:12px;justify-content:center}
.mock{margin:44px auto 0;max-width:760px;background:#12151d;border:1px solid rgba(255,255,255,.09);border-radius:16px;padding:18px;text-align:left}
.mock .bar{display:flex;gap:6px;margin-bottom:14px}.mock .bar i{width:8px;height:8px;border-radius:50%;background:#2a3040;display:block}
.rows{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.rows div{background:#191d28;border:1px solid rgba(255,255,255,.06);border-radius:10px;padding:12px}
.rows b{display:block;font-size:20px;letter-spacing:-.02em}.rows span{font-size:12px;color:#7c8597}
section{padding:50px 0}
h2{font-size:26px;letter-spacing:-.02em;margin:0 0 22px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.card{background:#12151d;border:1px solid rgba(255,255,255,.08);border-radius:14px;padding:22px}
.card h3{margin:0 0 8px;font-size:16px}.card p{margin:0;color:#9aa3b5;font-size:13px;line-height:1.65}
.ico{width:34px;height:34px;border-radius:9px;background:rgba(139,124,255,.14);display:grid;place-items:center;margin-bottom:14px;color:#a99dff;font-weight:700}
.price{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.plan{background:#12151d;border:1px solid rgba(255,255,255,.08);border-radius:14px;padding:24px}
.plan.best{border-color:#8b7cff;box-shadow:0 0 0 1px #8b7cff inset}
.plan h3{margin:0 0 6px;font-size:15px}.plan .num{font-size:32px;font-weight:700;letter-spacing:-.03em;margin:10px 0 16px}.plan .num small{font-size:13px;color:#7c8597;font-weight:400}
.plan ul{list-style:none;padding:0;margin:0 0 18px;color:#9aa3b5;font-size:13px;line-height:2}
.plan li::before{content:"✓ ";color:#7ee7a8}
footer{border-top:1px solid rgba(255,255,255,.07);color:#6f7789;font-size:12px;padding:26px 0;text-align:center;margin-top:30px}
@media(max-width:680px){h1{font-size:32px}.grid,.price{grid-template-columns:1fr}.rows{grid-template-columns:1fr}}
</style></head><body>
<div class="wrap">
  <nav><div class="logo"><i></i>Flux</div><div><a href="#features">功能</a><a href="#pricing">价格</a> <button class="btn p" style="margin-left:16px">免费试用</button></div></nav>
  <div class="hero">
    <span class="badge">v2.0 已上线 · 实时同步</span>
    <h1>让数据<span>流动</span>起来，<br>决策快人一步</h1>
    <p class="lead">Flux 把分散在各处的业务数据汇成一张实时看板，5 分钟接入，无需写代码。</p>
    <div class="cta"><button class="btn p" onclick="document.querySelector('#pricing').scrollIntoView()">开始免费试用</button><button class="btn g" onclick="document.querySelector('#features').scrollIntoView()">查看功能</button></div>
    <div class="mock"><div class="bar"><i></i><i></i><i></i></div>
      <div class="rows"><div><b>¥ 128.4k</b><span>今日成交额</span></div><div><b>2,841</b><span>活跃客户</span></div><div><b>+18.6%</b><span>周环比增长</span></div></div>
    </div>
  </div>
</div>
<div class="wrap" id="features"><section>
  <h2>为增长团队而生的三件套</h2>
  <div class="grid">
    <div class="card"><div class="ico">↗</div><h3>实时指标看板</h3><p>订单、流量、转化数据秒级更新，异常波动自动提醒，不再等日报。</p></div>
    <div class="card"><div class="ico">◈</div><h3>一键数据接入</h3><p>内置 30+ 常用数据源，连上就能用；字段自动对齐，无需清洗。</p></div>
    <div class="card"><div class="ico">✦</div><h3>团队协作分享</h3><p>看板一键分享给同事或客户，支持只读链接与权限控制。</p></div>
  </div>
</section></div>
<div class="wrap" id="pricing"><section>
  <h2>简单透明的价格</h2>
  <div class="price">
    <div class="plan"><h3>Starter</h3><div class="num">¥0<small> /月</small></div><ul><li>3 个数据源</li><li>基础看板</li><li>7 天数据保留</li></ul><button class="btn g" style="width:100%">免费开始</button></div>
    <div class="plan best"><h3>Pro</h3><div class="num">¥99<small> /月</small></div><ul><li>无限数据源</li><li>实时告警</li><li>1 年数据保留</li></ul><button class="btn p" style="width:100%">立即升级</button></div>
    <div class="plan"><h3>Team</h3><div class="num">¥299<small> /月</small></div><ul><li>包含 Pro 全部能力</li><li>10 个成员席位</li><li>专属客户成功</li></ul><button class="btn g" style="width:100%">联系销售</button></div>
  </div>
</section></div>
<footer>© 2026 Flux Inc. · 让数据流动起来</footer>
</body></html>`
}

export function portfolioHtml() {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>林夏 · 产品设计师</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f5f0;color:#16150f;font-family:ui-sans-serif,system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:880px;margin:0 auto;padding:56px 24px}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:1px solid #ded9cd;padding-bottom:26px}
h1{font-size:40px;line-height:1.1;letter-spacing:-.03em;margin:0 0 12px}
.tag{color:#77715f;font-size:15px;line-height:1.7;max-width:420px}
.status{font-size:12px;color:#1d6b45;background:#e2f2e8;border-radius:999px;padding:6px 12px;white-space:nowrap}
h2{font-size:13px;letter-spacing:.14em;text-transform:uppercase;color:#8a8371;margin:42px 0 16px}
.works{display:grid;grid-template-columns:repeat(2,1fr);gap:16px}
.work{display:block;text-decoration:none;color:inherit;background:#fff;border:1px solid #e6e1d5;border-radius:14px;padding:20px;transition:.18s}
.work:hover{transform:translateY(-2px);box-shadow:0 12px 28px rgba(40,34,18,.08)}
.work .cover{height:120px;border-radius:10px;margin-bottom:16px;display:grid;place-items:center;font-size:28px;font-weight:700;letter-spacing:-.02em}
.work h3{margin:0 0 6px;font-size:16px}.work p{margin:0;color:#77715f;font-size:13px;line-height:1.6}
.about{margin-top:44px;display:flex;justify-content:space-between;gap:24px;border-top:1px solid #ded9cd;padding-top:24px;font-size:13px;color:#77715f}
.about a{color:#16150f;text-decoration:none;border-bottom:1px solid #16150f}
@media(max-width:640px){.works{grid-template-columns:1fr}h1{font-size:30px}header{flex-direction:column;align-items:flex-start;gap:14px}}
</style></head><body><div class="wrap">
<header><div><h1>林夏<br>产品设计师</h1><p class="tag">把复杂的信息整理成简单、好用的界面。专注 SaaS 与效率工具，7 年经验。</p></div><span class="status">● 可接新项目</span></header>
<h2>精选作品</h2>
<div class="works">
  <a class="work" href="javascript:void(0)"><div class="cover" style="background:#e8e3ff;color:#4f46e5">Flux</div><h3>Flux 数据看板</h3><p>把 12 张报表收敛为一张实时看板，客户上手时间从 2 天缩到 10 分钟。</p></a>
  <a class="work" href="javascript:void(0)"><div class="cover" style="background:#dff3e7;color:#166534">Note</div><h3>Notes 笔记应用</h3><p>面向创作者的极简笔记，键盘优先的交互与离线优先的数据同步。</p></a>
  <a class="work" href="javascript:void(0)"><div class="cover" style="background:#fde9d9;color:#9a3412">Dock</div><h3>Dock 团队工作台</h3><p>任务、文档与日程的整合首页，减少跨工具切换的认知负担。</p></a>
  <a class="work" href="javascript:void(0)"><div class="cover" style="background:#e5eefc;color:#1d4ed8">Maps</div><h3>City Walk 地图</h3><p>用一张可交互地图串起城市漫步路线，获 2.3 万次收藏。</p></a>
</div>
<div class="about"><span>© 2026 林夏 · 上海</span><span>聊聊合作：<a href="javascript:void(0)">hello@linxia.design</a></span></div>
</div></body></html>`
}
