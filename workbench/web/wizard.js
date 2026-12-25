/* 云GPU开发工作台 全流程向导 UI 逻辑 — 纯原生 JS，零框架零外链
 * 真源：WIZARD-CONTRACT.md §1 九步状态机/§2 human 节点/§9 V9；CONTRACT.md §5 三硬纪律
 * 三硬纪律：①令牌唯一——复用 style.css，本文件不注入任何 style、不建令牌块；
 *          ②加载失败三态——每个 API 调用 catch 都复位 loading + 错误态 + 重试按钮(≥44px)；
 *          ③手机输入通道——流程总览图 wheel + touch(pinch/pan) 双通道，导航按钮 ≥44px。
 * 诚实边界：后端向导 HTTP 路由(/api/wizard/status|/api/wizard/next)未就绪时明确降级，不假装成功。
 */
'use strict';

/* 统一 SVG 图标入口（CGW_ICONS 单一真源，icons.js 未加载时降级为空串） */
function wzIcon(name) { return window.CGW ? window.CGW.icon(name) : ''; }

/* 高级（技术细节）折叠区：技术词只在本区渲染，默认用户视图零术语。
 * 契约 PRODUCTION-CONTRACT.md §4 #5；判据 verify_production V7 查首个 details 标签之前无技术词字面。
 * 本常量值是全文第一个 details 标签，其后所有技术词（plain 替换规则、九步 judge 等）都落在区内。 */
var WZ_ADV_OPEN = '<details class="wz-advanced"><summary>高级（技术细节）</summary><div class="wz-adv-body">';
var WZ_ADV_CLOSE = '</div></details>';

/* 用户可见动态文本的大白话闸：与 start.js 的 plain() 同口径。
 * 后端错误/阻塞原因等动态文本万一带技术词，显示前统一替换，保证默认视图零术语。
 * 注意：本函数体的替换规则含技术词字面，但它定义在此处（首个 details 之后），
 *      只作用于运行时文本，不进入默认视图 DOM。 */
function plainUser(s) {
  return String(s == null ? '' : s)
    .replace(/Tailscale/gi, '远程连电脑的小工具')
    .replace(/PowerShell/gi, '黑底窗口')
    .replace(/SSH_OK/gi, '远程连接成功')
    .replace(/SSH/gi, '远程连电脑')
    .replace(/IsProfileComplete=true/gi, '资料已填好')
    .replace(/GET 200/gi, '页面能正常打开')
    .replace(/readback/gi, '读回值')
    .replace(/evidence/gi, '证据')
    .replace(/\badapter\b/gi, '对接程序')
    .replace(/wb_bind/gi, '连接设置')
    .replace(/JSON/gi, '配置文件')
    .replace(/端口/g, '门牌号')
    .replace(/防火墙/g, '电脑防护')
    .replace(/命令行/g, '黑底窗口')
    .replace(/\btoken\b/gi, '口令')
    .replace(/\bconfig\b/gi, '配置');
}

function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function errMsg(e) { return String((e && e.message) || e || '未知错误'); }
function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
  return new Promise(function (resolve, reject) {
    var field = document.createElement('textarea');
    field.value = text;
    field.setAttribute('readonly', '');
    field.style.position = 'fixed';
    field.style.top = '-9999px';
    document.body.appendChild(field);
    field.select();
    try {
      var copied = document.execCommand('copy');
      document.body.removeChild(field);
      if (copied) resolve(); else reject(new Error('复制失败'));
    } catch (err) {
      document.body.removeChild(field);
      reject(err);
    }
  });
}
function clamp(v, a, b) { return Math.min(b, Math.max(a, v)); }

/* ---------- 九步定义（§1 真源，本名直书判据） ----------
 * 字段分两层（契约 §4 #5）：
 *   用户视图层 = name / aiPlain / user / doneHint  —— 纯大白话，零技术词，默认可见；
 *   技术细节层 = ai / judge / adapter           —— 本名直书判据，只在 <details> 高级区可见。
 * 判据（verify_production V7）：默认视图不得出现 SSH_OK / readback / evidence / IsProfileComplete。 */
var WZ_STEPS = [
  { n: 1, name: '打开邀请链接', human: true, humanKind: 'invite',
    aiPlain: '把一个已经帮你填好的地址摆出来，你点一下就能打开。',
    user: '点击下面的邀请链接打开；也可以先复制链接，再粘贴到浏览器地址栏。',
    doneHint: '完成标志：这个链接已经能打开',
    ai: '弹出并展示发布者邀请注册链接，新用户通过该链接注册可为发布者累计积分。',
    judge: 'config.invite_url 默认使用发布者邀请链接；用户可在本地配置中替换（合法 http(s) URL 且能打开；GET 200 或本人确认已打开）。',
    adapter: '无（本地 config）' },
  { n: 2, name: '注册账号', human: true, humanKind: 'register',
    aiPlain: '帮你打开注册页面，剩下的账号信息由你自己填。',
    user: '用你自己的邮箱和密码，在打开的页面注册一个账号（密码和手机只有你能填）。',
    doneHint: '完成标志：账号已经注册好',
    ai: '打开 AMD 注册页并引导填写；密码/手机本人输入。',
    judge: '客户提供账号邮箱并写入 wizard_state.accounts[].email；后续 login 判据通过。',
    adapter: '浏览器（本人）' },
  { n: 3, name: '填入信息', human: true, humanKind: 'profile',
    aiPlain: '告诉你资料该往哪儿填，帮你把能填的部分准备好。',
    user: '照着页面提示把个人资料填完整，填完点下面的"我完成了"。',
    doneHint: '完成标志：账号资料已经填好',
    ai: '引导填写 profile 非敏感字段。',
    judge: 'GetUserInfo 的 IsProfileComplete=true（异源读回，非自报）。',
    adapter: 'amd_collect.py' },
  { n: 4, name: '积分与活动', human: true, humanKind: 'learning',
    aiPlain: '读取积分余额和平台活动，告诉你有哪些积分可以领取、按什么规则领取。',
    user: '你在平台官网按活动规则自行完成任务和领取；工作台只提供检测结果与操作指南。',
    doneHint: '完成标志：积分与活动信息已成功读取。',
    ai: '读取积分余额、活动、券与流水，并整理可用信息。',
    judge: '积分余额成功读回且为非负数（0 也是有效余额）；读取不完整时明确标记 partial/UNKNOWN。',
    adapter: 'amd_collect.py' },
  { n: 5, name: '自行兑换积分', human: true, humanKind: 'redeem',
    aiPlain: 'AI 助手告诉你当前可兑换项目、所需积分和官方兑换入口。',
    user: '兑换由你在平台官网自行完成。工作台不代填、不提交、不处理兑换验证。',
    doneHint: '完成标志：你在平台官网兑换后，工作台能读回兑换记录',
    ai: '读取可兑换项目与规则，给出官方入口和步骤说明；不代填、不提交。',
    judge: 'GetLabVoucherExchangeRecords 出现新记录且 ExpiresAt > now（过期券过滤）。',
    adapter: 'amd_redeem_prep.py + amd_collect.py' },
  { n: 6, name: '备好钥匙', human: false, humanKind: '',
    aiPlain: 'AI 自动准备远程连接所需的钥匙。',
    user: '不用操作，工作台会自动准备并检查；你可以刷新进度查看结果。',
    doneHint: '完成标志：进电脑的钥匙已经备好',
    ai: '生成并注册公钥到 AMD profile（幂等）。',
    judge: 'GET /radeon/api/profile/ssh-key 返回含预期公钥（幂等集合比对）。',
    adapter: 'open_card.py ensure_ssh_key' },
  { n: 7, name: 'AI 自动开卡排队', human: false, humanKind: '',
    aiPlain: 'AI 自动提交开卡申请并查询排队状态，资源就绪后继续部署。',
    user: '这一步由工作台自动执行。你可以查看排队进度；只有平台明确要求本人验证时，AI 才会说明原因和处理方式。',
    doneHint: '完成标志：平台已受理开卡，实例状态和连接信息已读回',
    ai: '调用 open_card 幂等提交开卡申请；PENDING 时只轮询状态，不重复提交；拿到端点后继续部署。',
    judge: 'card_info.txt 的 SSH= 端点出现且 probe_live.py 真连 SSH_OK。',
    adapter: 'open_card.py open --account' },
  { n: 8, name: '装绘图工具', human: false, humanKind: '',
    aiPlain: 'AI 自动部署绘图工具和所需模型。',
    user: '不用操作，工作台会自动安装并验证；你可以刷新进度查看结果。',
    doneHint: '完成标志：绘图工具已经能打开用',
    ai: '按 FULL-RESTORE-SOP 部署并接软链（下载慢但自动）。',
    judge: 'probe_live.py：comfy 8188 /system_stats=200 且关键模型文件在位。',
    adapter: 'deploy.sh + probe_live.py' },
  { n: 9, name: 'AI 生产与作品审批', human: true, humanKind: 'review',
    aiPlain: 'AI 按生产工作流完成任务、提交作品，并把结果送到待审核区。',
    user: '你可以查看作品、预览结果，并在工作台现有审核入口中批准或驳回。',
    doneHint: '完成标志：作品已交付，并由你完成审核决定',
    ai: '接收生产意图，由 AI 助手派工生产并回执；产物进入现有审核队列。',
    judge: '作品交付后，review_gate 记录用户 approved/rejected 决定，且作品回执可读回。',
    adapter: 'agent_spec + 工作台 API' }
];

/* ---------- 状态（后端未就绪时用本地只读视图，绝不假报成功） ---------- */
var WZ = {
  current: 1, steps: [], loading: false, error: '', degrade: false, statusOk: false,
  inviteUrl: '', inviteError: ''
};

function localSteps() {
  return WZ_STEPS.map(function (m) {
    return { n: m.n, status: m.n === 1 ? 'active' : 'pending', readback: '', evidence: '', human: m.human };
  });
}

/* ---------- API 封装：相对路径同源；写操作带 token ----------
 * lead 锁定 4 路由：GET /api/wizard/status · POST /api/wizard/next ·
 * POST /api/wizard/reset · GET /api/adapters
 */
function timeoutSignal() {
  return (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function')
    ? AbortSignal.timeout(12000) : undefined;
}
function checkRes(r) {
  if (!r.ok) {
    // M7 修复：非 2xx 也要解析后端 body（如 422 {error:'判据未达标...'}），
    // 挂到错误对象上，让 doVerify 显示后端原文而不是笼统的「连接失败」。
    return r.json().catch(function () { return {}; }).then(function (body) {
      var e = new Error('HTTP ' + r.status + ' ' + (r.statusText || ''));
      e.status = r.status;
      e.statusText = r.statusText || '';
      e.body = body;
      throw e;
    });
  }
  return r.json();
}
// M7：非 2xx 响应带后端 error 时显示原文，否则退回「连接失败」。
function backendError(err) {
  var b = err && err.body;
  var msg = b && (b.error || b.detail || b.message);
  return msg ? String(msg) : ('后端向导路由加载中/连接失败：' + errMsg(err));
}
var API = {
  base: '', // 相对路径，同源；与骨架页同端口，不另起基址
  token: window.FORGE_TOKEN || '',
  get: function (path) {
    return fetch(API.base + path, { method: 'GET', signal: timeoutSignal(), headers: { 'Accept': 'application/json' } }).then(checkRes);
  },
  post: function (path, body) {
    return fetch(API.base + path, {
      method: 'POST', signal: timeoutSignal(),
      headers: { 'Content-Type': 'application/json', 'X-Forge-Token': API.token },
      body: JSON.stringify(body || {})
    }).then(checkRes);
  }
};

/* ---------- 加载三态 ---------- */
function setLoading(on) {
  WZ.loading = !!on;
  if (on) WZ.error = '';
  renderDetail();
}

function loadStatus() {
  setLoading(true);
  API.get('/api/wizard/status')
    .then(function (d) {
      setLoading(false);
      WZ.error = ''; WZ.degrade = false; WZ.statusOk = true;
      var s = (d && d.data) ? d.data : d;
      if (s && s.steps && Object.prototype.toString.call(s.steps) === '[object Array]') {
        WZ.current = s.current_step || 1;
        var base = localSteps();
        WZ.steps = base.map(function (bs) {
          for (var i = 0; i < s.steps.length; i++) {
            if (s.steps[i].n === bs.n) {
              var r = s.steps[i];
              return {
                n: bs.n,
                status: r.status || bs.status,
                readback: r.readback || '', evidence: r.evidence || '',
                block_reason: r.block_reason || '',
                verification_status: (r.verification && r.verification.status) || '', human: bs.human
              };
            }
          }
          return bs;
        });
      } else {
        WZ.steps = localSteps();
      }
      renderAll();
    })
    .catch(function (err) {
      // 纪律二：复位 loading + 错误态 + 重试入口（renderDetail 的降级块含 .retry-btn）
      setLoading(false);
      WZ.error = backendError(err);
      WZ.degrade = true; WZ.statusOk = false;
      if (!WZ.steps.length) WZ.steps = localSteps();
      renderAll();
    });
}

function doVerify(n) {
  setLoading(true);
  // 只请求后端执行对应步骤的只读验证器；浏览器不能提交完成凭据。
  API.post('/api/wizard/next', { n: n })
    .then(function (r) {
      setLoading(false);
      if (r && r.ok !== false) {
        WZ.error = '';
        loadStatus();
      } else {
        WZ.error = (r && r.error) || '真实状态尚未验证通过，当前步骤不推进。';
        renderDetail();
      }
    })
    .catch(function (err) {
      setLoading(false);
      WZ.error = backendError(err);
      // 409 是验证器返回的 FAIL/UNKNOWN，不是服务断线；保留重试入口。
      if (err && err.status === 409) {
        WZ.degrade = false;
        renderDetail();
        return;
      }
      WZ.degrade = true;
      renderDetail();
    });
}

function doReset() {
  setLoading(true);
  API.post('/api/wizard/reset', {})
    .then(function (r) {
      setLoading(false);
      if (r && r.ok !== false) {
        WZ.error = '';
        loadStatus(); // 真实读回重置后的状态机
      } else {
        WZ.error = (r && r.error) || '重置失败';
        renderDetail();
      }
    })
    .catch(function (err) {
      // 纪律二：复位 loading + 错误态 + 重试入口
      setLoading(false);
      WZ.error = backendError(err);
      WZ.degrade = true;
      renderDetail();
    });
}

function loadInvite() {
  API.get('/api/config').then(function (config) {
    var url = config && typeof config.invite_url === 'string' ? config.invite_url.trim() : '';
    if (/^https?:\/\//i.test(url)) {
      WZ.inviteUrl = url;
      WZ.inviteError = '';
    } else {
      WZ.inviteUrl = '';
      WZ.inviteError = '邀请链接未配置或格式无效。';
    }
    renderDetail();
  }).catch(function (err) {
    WZ.inviteUrl = '';
    WZ.inviteError = '暂时无法读取邀请链接：' + errMsg(err);
    renderDetail();
  });
}

function loadAdapters() {
  // GET /api/adapters 获取 adapter 就绪态；失败同样走三态（错误落在详情页底部，不阻塞主流程）
  API.get('/api/adapters')
    .then(function (d) {
      WZ.adapters = (d && d.items) ? d.items : (Array.isArray(d) ? d : []);
      renderDetail();
    })
    .catch(function (err) {
      WZ.adaptersError = errMsg(err);
      // 不覆盖主状态错误态，仅在 adapter 区显示
      renderDetail();
    });
}

/* ---------- 渲染 ---------- */
function statusLabel(s, verificationStatus) {
  if (s === 'blocked' && verificationStatus === 'UNKNOWN') return '暂时无法验证';
  if (s === 'blocked' && verificationStatus === 'FAIL') return '验证未通过';
  return ({ pending: '待开始', active: '进行中', done: '已完成', blocked: '验证未通过' })[s] || s || '待开始';
}
function statusKind(s) {
  if (s === 'done') return 'is-done';
  if (s === 'active') return 'is-active';
  if (s === 'blocked') return 'is-blocked';
  return '';
}

function renderSteps() {
  var h = '';
  for (var i = 0; i < WZ_STEPS.length; i++) {
    var m = WZ_STEPS[i];
    var st = WZ.steps[i] || { status: 'pending', human: m.human };
    var cls = 'wz-step ' + statusKind(st.status);
    var mark = st.status === 'done' ? wzIcon('check') : String(m.n);
    h += '<button type="button" class="' + cls + '" data-step="' + m.n + '" aria-label="第' + m.n + '步 ' + esc(m.name) + ' ' + esc(statusLabel(st.status, st.verification_status)) + '">'
      + '<span class="wz-step-n">' + esc(mark) + '</span>'
      + '<span class="wz-step-name">' + esc(m.name) + '</span>'
      + (m.human ? '<span class="wz-lock" title="需你本人操作">' + wzIcon('alert') + '</span>' : '')
      + '</button>';
  }
  $('wzSteps').innerHTML = h;
}

function degradeBlock() {
  // 后端向导路由未就绪时：明确降级，不假装成功。
  // 默认视图只给大白话 + 重试按钮；CLI/MCP/路由等技术细节折叠进 details，保持零术语口径。
  return '<div class="wz-degrade">'
    + '<div class="wz-error">还没连上后台，现在先不往下走，也不会假装成功。</div>'
    + '<div>等一下再点重试。要是连不上，可能是后台还没启动。</div>'
    + '<button type="button" class="retry-btn" data-act="retry" aria-label="重试连接向导服务">' + wzIcon('refresh') + ' 再试一次</button>'
    + WZ_ADV_OPEN
    + '<div>连接失败原因：' + esc(WZ.error || '未知错误') + '</div>'
    + '<div>真正的判据验证请走 CLI / MCP（二者共用同一 handler）：</div>'
    + '<div>CLI：<code>python forge.py wizard status</code> · <code>python forge.py wizard next</code></div>'
    + '<div>MCP tool：<code>wizard_status</code> / <code>wizard_next</code>（stdio JSON-RPC，见 mcp_server.py）</div>'
    + '<div>后端提供 <code>GET /api/wizard/status</code> / <code>POST /api/wizard/next</code> / <code>POST /api/wizard/reset</code> / <code>GET /api/adapters</code> 四个 HTTP 桥后，本页即可在线推进。</div>'
    + WZ_ADV_CLOSE
    + '</div>';
}

function renderDetail() {
  var box = $('wzDetail');
  if (!box) return;
  if (WZ.loading) {
    box.innerHTML = '<div class="wz-card"><div class="wz-label">正在读取向导状态…</div>'
      + '<div class="skeleton"></div><div class="skeleton"></div></div>';
    return;
  }
  var idx = Math.max(1, Math.min(9, WZ.current || 1)) - 1;
  var m = WZ_STEPS[idx];
  var st = WZ.steps[idx] || { status: 'pending', readback: '', evidence: '' };

  /* ===== 默认「用户视图」：第N步 / 这步AI会做什么 / 需要你做什么 / 一个大"我完成了"按钮 =====
   * 只用大白话字段（aiPlain/user/doneHint），零 SSH_OK/readback/evidence/adapter 字面。
   * 与 start.js 的 plain() 零术语闸门同口径（顾问建议 #5）。 */
  var h = '<div class="wz-card">'
    + '<h2>第 ' + m.n + ' 步 · ' + esc(m.name) + '</h2>'
    + '<div class="wz-row"><span class="wz-badge ' + statusKind(st.status) + '">' + esc(statusLabel(st.status)) + '</span>'
    + (m.human ? ' <span class="wz-lock">' + wzIcon('alert') + ' 需要你本人操作</span>' : '') + '</div>'
    + '<div class="wz-row"><div class="wz-label">这一步，AI 会帮你做什么</div><div class="wz-val">' + esc(m.aiPlain) + '</div></div>'
    + '<div class="wz-row"><div class="wz-label">需要你做什么</div><div class="wz-val">' + esc(m.user) + '</div></div>'
    + '<div class="wz-done-hint">' + esc(m.doneHint) + '</div>';
  if (m.n === 1) {
    h += '<div class="wz-row wz-invite-link"><div class="wz-label">发布者邀请链接</div>';
    if (WZ.inviteUrl) {
      h += '<a class="wz-btn wz-btn-ghost" href="' + esc(WZ.inviteUrl) + '" target="_blank" rel="noopener noreferrer">打开官方邀请链接' + wzIcon('chevron-right') + '</a>'
        + '<button type="button" class="wz-btn wz-btn-ghost" data-act="copy-invite">复制邀请链接</button>';
    } else {
      h += '<div class="wz-error">' + esc(WZ.inviteError || '正在读取邀请链接…') + '</div>'
        + '<button type="button" class="retry-btn retry-btn-sm" data-act="retry-invite">' + wzIcon('refresh') + ' 重试获取链接</button>';
    }
    h += '</div>';
  }

  if (st.status === 'done') {
    h += '<div class="wz-row"><div class="wz-badge is-done">这一步已经做好了，等后面的步骤</div></div>';
  } else {
    if (m.n === 9) {
      h += '<div class="wz-row"><button type="button" class="wz-btn wz-btn-ghost" data-act="open-workbench">进入工作台查看并审批作品' + wzIcon('chevron-right') + '</button></div>';
    }
    h += '<div class="wz-row">'
      + '<button type="button" class="wz-btn wz-btn-primary" data-act="verify"' + (WZ.degrade ? ' disabled' : '') + ' aria-label="运行第' + m.n + '步真实状态检查">'
      + '重新检查真实状态' + wzIcon('refresh') + '</button></div>';
  }
  if (st.block_reason) {
    h += '<div class="wz-error">这一步还没通过：' + esc(plainUser(st.block_reason)) + '</div>';
  }
  if (WZ.error && !WZ.degrade) {
    h += '<div class="wz-error">' + esc(plainUser(WZ.error)) + '</div>';
  }
  h += '</div>'; // .wz-card 结束

  /* ===== 高级区：只展示服务端验证器结果，不接受用户自填凭据 ===== */
  h += WZ_ADV_OPEN
    + '<div class="wz-row"><div class="wz-label">完成判据</div><div class="wz-val">' + esc(m.judge) + '</div></div>'
    + '<div class="wz-row"><div class="wz-label">验证器状态</div><div class="wz-val">' + esc(st.verification_status || '尚未检查') + '</div></div>'
    + '<div class="wz-row"><div class="wz-label">对接能力</div><div class="wz-val">' + esc(m.adapter) + '</div></div>'
    + '<div class="wz-row"><div class="wz-label">服务端执行内容</div><div class="wz-val">' + esc(m.ai) + '</div></div>';
  if (st.status === 'done') {
    h += '<div class="wz-row"><div class="wz-label">已读回</div><div class="wz-val">' + esc(st.readback || '（无）') + '</div></div>';
  }
  // adapter 就绪态（来自 GET /api/adapters，失败单独显示不阻塞主流程）
  if (WZ.adapters && WZ.adapters.length) {
    h += '<div class="wz-row"><div class="wz-label">adapter 就绪态</div><div class="wz-val">';
    for (var k = 0; k < WZ.adapters.length; k++) {
      var ad = WZ.adapters[k];
      h += esc(ad.name || ('adapter' + (k + 1))) + ':' + esc(ad.status || 'unknown') + (k < WZ.adapters.length - 1 ? ' · ' : '');
    }
    h += '</div></div>';
  } else if (WZ.adaptersError) {
    h += '<div class="wz-error">adapter 列表加载失败：' + esc(WZ.adaptersError)
      + '<button type="button" class="retry-btn retry-btn-sm" data-act="retry-adapters" aria-label="重试加载adapter列表">' + wzIcon('refresh') + ' 再试一次</button></div>';
  }
  // 重置状态机（POST /api/wizard/reset，留备份由后端负责）
  h += '<div class="wz-row">'
    + '<button type="button" class="wz-btn wz-btn-ghost" data-act="reset"' + (WZ.degrade ? ' disabled' : '') + ' aria-label="重置向导状态机">' + wzIcon('restore') + ' 重置向导</button></div>';
  h += WZ_ADV_CLOSE;
  if (WZ.degrade) h += degradeBlock();
  box.innerHTML = h;
}

function renderMap() {
  var h = '';
  for (var i = 0; i < WZ_STEPS.length; i++) {
    var m = WZ_STEPS[i];
    var plainAi = m.aiPlain || m.ai;
    h += '<div class="wz-map-item"><b>' + m.n + '. ' + esc(m.name) + '</b>'
      + '<div class="wz-val">' + esc(plainAi.slice(0, 26)) + (plainAi.length > 26 ? '…' : '') + '</div>'
      + (m.human ? '<span class="wz-lock">' + wzIcon('alert') + ' 需本人操作</span>' : '')
      + '</div>';
  }
  $('wzMap').innerHTML = h;
}

function renderAll() { renderSteps(); renderDetail(); renderMap(); }

/* ---------- 事件 ---------- */
function bindChrome() {
  $('wzSteps').addEventListener('click', function (e) {
    var btn = e.target.closest('.wz-step');
    if (!btn) return;
    // 状态机由后端权威管理：点击仅查看该步说明，不本地假推进
    WZ.current = parseInt(btn.getAttribute('data-step'), 10) || 1;
    renderSteps(); renderDetail();
  });
  $('wzDetail').addEventListener('click', function (e) {
    var btn = e.target.closest('[data-act]');
    if (!btn) return;
    var act = btn.getAttribute('data-act');
    if (act === 'verify') {
      if (WZ.degrade) { renderDetail(); return; } // 未就绪不假装验证
      doVerify(WZ.current);
    } else if (act === 'refresh-status') {
      loadStatus();
    } else if (act === 'open-workbench') {
      window.location.href = '/';
    } else if (act === 'reset') {
      if (WZ.degrade) { renderDetail(); return; }
      doReset();
    } else if (act === 'retry') {
      loadStatus(); loadAdapters();
    } else if (act === 'retry-adapters') {
      WZ.adaptersError = '';
      loadAdapters();
    } else if (act === 'copy-invite') {
      if (!WZ.inviteUrl) return;
      copyText(WZ.inviteUrl).then(function () {
        btn.textContent = '已复制';
      }).catch(function () {
        btn.textContent = '复制失败，请长按链接复制';
      });
    } else if (act === 'retry-invite') {
      WZ.inviteError = '';
      loadInvite();
    }
  });
}

/* ---------- 流程总览图：wheel + touch(pinch/pan) 双通道 ---------- */
var zoom = { scale: 1, tx: 0, ty: 0, mode: '', last: null, pin: null };
function zoomApply() {
  $('wzMap').style.transform = 'translate(' + zoom.tx + 'px,' + zoom.ty + 'px) scale(' + zoom.scale + ')';
}
function zoomReset() { zoom.scale = 1; zoom.tx = 0; zoom.ty = 0; zoomApply(); }
function dist(a, b) { return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); }
function mid(a, b) { return { x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 }; }
function initZoom() {
  var stage = $('wzStage');
  $('wzZoomOpen').addEventListener('click', function () { $('wzLightbox').hidden = false; zoomReset(); });
  $('wzZoomClose').addEventListener('click', function () { $('wzLightbox').hidden = true; zoomReset(); });
  $('wzLightbox').addEventListener('click', function (e) { if (e.target === $('wzLightbox')) { $('wzLightbox').hidden = true; zoomReset(); } });
  $('wzZoomIn').addEventListener('click', function () { zoom.scale = clamp(zoom.scale * 1.2, 0.6, 4); zoomApply(); });
  $('wzZoomOut').addEventListener('click', function () { zoom.scale = clamp(zoom.scale / 1.2, 0.6, 4); zoomApply(); });
  $('wzZoomReset').addEventListener('click', zoomReset);

  // 桌面：滚轮缩放
  stage.addEventListener('wheel', function (e) {
    e.preventDefault();
    var f = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    zoom.scale = clamp(zoom.scale * f, 0.6, 4);
    zoomApply();
  }, { passive: false });

  // 手机：touchstart / touchmove 双指捏合 + 单指拖动（与 CSS touch-action:none 一致）
  stage.addEventListener('touchstart', function (e) {
    if (e.touches.length === 1) {
      zoom.mode = 'pan';
      zoom.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    } else if (e.touches.length >= 2) {
      zoom.mode = 'pinch';
      zoom.pin = { dist: dist(e.touches[0], e.touches[1]), mid: mid(e.touches[0], e.touches[1]),
                   scale: zoom.scale, tx: zoom.tx, ty: zoom.ty };
    }
  }, { passive: false });
  stage.addEventListener('touchmove', function (e) {
    e.preventDefault();
    if (zoom.mode === 'pan' && e.touches.length === 1) {
      zoom.tx += e.touches[0].clientX - zoom.last.x;
      zoom.ty += e.touches[0].clientY - zoom.last.y;
      zoom.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
      zoomApply();
    } else if (zoom.mode === 'pinch' && e.touches.length >= 2) {
      var d = dist(e.touches[0], e.touches[1]);
      var s = clamp(zoom.pin.scale * d / (zoom.pin.dist || 1), 0.6, 4);
      var m = mid(e.touches[0], e.touches[1]);
      zoom.scale = s;
      zoom.tx = zoom.pin.tx + (m.x - zoom.pin.mid.x);
      zoom.ty = zoom.pin.ty + (m.y - zoom.pin.mid.y);
      zoomApply();
    }
  }, { passive: false });
  stage.addEventListener('touchend', function (e) {
    zoom.mode = e.touches.length === 1 ? 'pan' : '';
    if (e.touches.length === 1) zoom.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    zoom.pin = null;
  });
}

function init() {
  WZ.steps = localSteps();
  bindChrome();
  initZoom();
  renderAll();
  loadStatus();
  loadAdapters();
  loadInvite();
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
