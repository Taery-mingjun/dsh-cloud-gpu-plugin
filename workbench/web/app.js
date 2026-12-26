/* 云GPU开发工作台 UI 逻辑 — 纯原生 JS，零框架零外链
 * 契约真源：CONTRACT.md §2 API 路由表 / §5 P0 三硬纪律
 * 三硬纪律：①令牌唯一见 style.css ②加载失败三态见 loadView().catch ③手机 wheel+touch 见灯箱手势段
 */
'use strict';

/* ---------- API 封装 ---------- */
function timeoutSignal() {
  // 超时 12s；旧引擎无 timeout 时降级为无 signal（不影响浏览器主路径）
  return (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function')
    ? AbortSignal.timeout(12000)
    : undefined;
}
function checkRes(r) {
  if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + (r.statusText || ''));
  return r.json();
}
var API = {
  base: window.FORGE_API_BASE || '',
  token: window.FORGE_TOKEN || '',
  get: function (path) {
    return fetch(API.base + path, {
      method: 'GET',
      credentials: 'same-origin',
      signal: timeoutSignal(),
      headers: { 'Accept': 'application/json' }
    }).then(checkRes);
  },
  post: function (path, body) {
    // 写操作自动带 X-Forge-Token 与同源会话 cookie（人工闸 / 批量审核必需）
    return fetch(API.base + path, {
      method: 'POST',
      credentials: 'same-origin',
      signal: timeoutSignal(),
      headers: { 'Content-Type': 'application/json', 'X-Forge-Token': API.token },
      body: JSON.stringify(body || {})
    }).then(checkRes);
  }
};

/* ---------- 工具 ---------- */
function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function $(id) { return document.getElementById(id); }
function clamp(v, a, b) { return Math.min(b, Math.max(a, v)); }
function errMsg(e) { return String((e && e.message) || e || '未知错误'); }
function cgwIcon(name) { return window.CGW ? window.CGW.icon(name) : ''; }

/* ---------- 视图配置（严格按 CONTRACT §2 路由） ---------- */
var VIEWS = {
  platforms:  { title: '平台首页', api: null, search: false },
  projects:   { title: '项目', api: '/api/projects', search: false },
  batches:    { title: '批次',   api: '/api/batches',    search: false },
  backup:     { title: '本地备份', api: '/api/backup/status', search: false },
  experience: { title: '经验',   api: '/api/experience', search: true  },
  recipes:    { title: '配方',   api: '/api/recipes',    search: false },
  workflows:  { title: '工作流', api: '/api/workflows',  search: false },
  production: { title: '导演生产', api: null, search: false },
  gallery: { title: '作品', api: null, search: true },
  reproduction: { title: '复现工作流', api: null, search: false },
  flywheel:   { title: '复利',   api: '/api/flywheel/rates', search: false },
  settings:   { title: '设置',   api: '/api/config',     search: false }
};

var state = {
  currentView: 'gallery',
  cache: {},          // view -> 原始数据
  loading: {},        // view -> bool
  error: {},          // view -> 错误信息
  firstDone: {},      // view -> 是否已加载过（首次骨架提示用）
  requestSeq: {},     // view -> 最新请求序号，丢弃过期响应
  selected: {},       // view -> 选中项
  query: '',
  version: '',
  configError: '',
  language: 'zh',
  theme: 'dark',
  projectPage: null,
  reviewBaseUrl: 'http://127.0.0.1:18201',
  productionProject: null,
  productionRecord: null,
  productionShots: [],
  productionEpisode: '',
  productionReport: null,
  reproGraph: '',
  reproSlots: '{}',
  reproSidecar: '',
  reproHistory: '', reproCapturePrefix: '', reproSeed: '', reproPrefix: '', reproSeeds: '',
  reproMediaId: '', reproRel: '', reproName: '', reproRunId: '', reproGraphFp: '',
  reproResult: null
};

/* ---------- 状态渲染：加载 / 错误 / 空 / 内容 ---------- */
function setLoading(view, on) {
  state.loading[view] = !!on;
  if (on) state.error[view] = null;
  if (state.currentView === view && on) renderSkeleton(view);
}

function renderSkeleton(view) {
  var first = !state.firstDone[view];
  var note = first
    ? '<div class="state-note">首次加载约需数秒，正在连接服务…</div>'
    : '<div class="state-note">加载中…</div>';
  $('listPane').innerHTML = note
    + '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
}

// 加载失败三态核心：错误态 + 复位 loading + 重试按钮（min-height 44px 由 .retry-btn 保证）
function renderError(view, err, retry) {
  state.error[view] = errMsg(err);
  $('listPane').innerHTML =
    '<div class="state state-error">'
    + '<div>加载失败：' + esc(state.error[view]) + '</div>'
    + '<button type="button" class="retry-btn" id="retryBtn" aria-label="重试加载' + esc(VIEWS[view].title) + '">'
    + cgwIcon('refresh') + ' 再试一次</button>'
    + '</div>';
  var btn = $('retryBtn');
  if (btn) btn.addEventListener('click', function () { retry(); });
}

function renderEmpty(view) {
  $('listPane').innerHTML = '<div class="state">暂无' + esc(VIEWS[view].title) + '数据</div>';
}

/* ---------- 数据加载（每个 API.get 的 catch 都做：复位 loading + 错误态 + 重试按钮） ---------- */
function loadView(view, opts) {
  opts = opts || {};
  // M-06（ADR-007）：平台入口与导演生产仅内部通道可达，小白导航无法进入
  if ((view === 'platforms' || view === 'production') && opts.internal !== true) view = 'gallery';
  state.currentView = view;
  state.projectPage = null;
  $('workspace').classList.remove('is-platform-home', 'is-project-home', 'is-project-detail', 'is-production-view', 'is-reproduction-view', 'is-works-home');
  var requestId = (state.requestSeq[view] || 0) + 1;
  state.requestSeq[view] = requestId;
  if (opts.clearQuery) state.query = '';

  // 更新导航选中态（统一写法：.is-active）
  var items = document.querySelectorAll('.nav-item');
  for (var i = 0; i < items.length; i++) {
    var active = items[i].getAttribute('data-view') === view;
    items[i].classList.toggle('is-active', active);
    if (active) items[i].setAttribute('aria-current', 'page');
    else items[i].removeAttribute('aria-current');
  }
  $('viewTitle').textContent = VIEWS[view].title;
  $('searchWrap').classList.toggle('is-visible', !!VIEWS[view].search);
  $('searchInput').value = state.query;
  $('searchInput').placeholder = '搜索' + VIEWS[view].title + '…';
  applyPreferences();
  $('detailPane').innerHTML = '<div class="detail-empty">选择左侧列表中的一项查看详情</div>';

  if (view === 'platforms') {
    $('workspace').classList.add('is-platform-home');
    renderPlatformsHome();
    return;
  }
  if (view === 'production') {
    renderProductionView();
    return;
  }
  if (view === 'reproduction') {
    renderReproductionView();
    return;
  }
  if (view === 'gallery') {
    renderGalleryView();
    return;
  }

  var path = VIEWS[view].api;
  if (view === 'batches' && state.batchProject) {
    path += '?project=' + encodeURIComponent(state.batchProject);
  }
  if (view === 'experience' && state.query) {
    path = '/api/experience/search?q=' + encodeURIComponent(state.query);
  }

  setLoading(view, true);
  API.get(path)
    .then(function (data) {
      if (state.requestSeq[view] !== requestId) return; // 新请求已发出，忽略旧响应
      setLoading(view, false);              // 成功也复位 loading
      state.firstDone[view] = true;
      if (view === 'experience' && state.query) {
        state.cache[view] = data && data.items ? data : { items: [] };
      } else {
        state.cache[view] = data;
      }
      renderList(view);
    })
    .catch(function (err) {
      if (state.requestSeq[view] !== requestId) return; // 旧请求失败不能覆盖新请求状态
      // 复位 loading + 显示错误态 + 渲染重试按钮（三件事缺一即违反 §5 纪律二）
      setLoading(view, false);
      renderError(view, err, function () { loadView(view, { first: false }); });
    });
}

function itemsOf(view) {
  var d = state.cache[view];
  if (!d) return [];
  if (Array.isArray(d)) return d;
  return d.items || [];
}

function renderBackup(data) {
  data = data || {};
  var stateLabel = data.state || 'NOT_RUN';
  var categories = Array.isArray(data.categories) ? data.categories : [];
  var labels = { model_matrix: '模型矩阵', scripts: '执行脚本', media: '图片与视频', prompts: '提示词' };
  var counts = data.category_counts || {};
  var categoryHtml = categories.map(function (key) {
    return '<span class="badge">' + esc(labels[key] || key) + '：' + esc(counts[key] || 0) + ' 个文件</span>';
  }).join(' ');
  var errors = Array.isArray(data.errors) ? data.errors : [];
  var remoteState = data.remote_gpu_sync || 'NOT_DEPLOYED';
  var remoteMessage = remoteState === 'SUCCESS' ? '远端 SSH 增量检查成功；检测到的变更已归档。'
    : remoteState === 'PARTIAL' ? '远端备份部分失败；请检查错误列表。'
    : remoteState === 'NOT_DEPLOYED' ? '当前没有已部署的 GPU 实例，远端备份将在实例部署后运行。'
    : remoteState === 'SSH_KEY_UNAVAILABLE' ? '本机 SSH 私钥不可用，远端备份未执行。'
    : '远端备份状态：' + remoteState;
  var errorHtml = errors.length
    ? '<p class="state state-error">最近一次备份有 ' + errors.length + ' 项错误；请检查来源目录和文件权限。</p>'
    : '<p class="state-note">最近一次备份没有报告文件错误。</p>';
  $('listPane').innerHTML =
    '<section class="backup-panel"><h2>资产自动备份</h2>'
    + '<p>工作台启动时自动备份，并每 15 分钟增量检查一次。</p>'
    + '<div class="backup-categories">' + categoryHtml + '</div>'
    + '<dl class="backup-stats">'
    + '<div><dt>状态</dt><dd>' + esc(stateLabel) + '</dd></div>'
    + '<div><dt>文件数</dt><dd>' + esc(data.files || 0) + '</dd></div>'
    + '<div><dt>备份数据量</dt><dd>' + esc(data.bytes || 0) + ' 字节</dd></div>'
    + '<div><dt>最近运行</dt><dd>' + esc(data.last_run_at || '尚未运行') + '</dd></div>'
    + '<div><dt>本地目录</dt><dd class="backup-path">' + esc(data.destination || '') + '</dd></div>'
    + '</dl>'
    + '<div class="backup-actions"><button type="button" class="tool-btn" id="backupRunNow">立即备份</button>'
    + '<button type="button" class="tool-btn" id="backupVerify">校验备份</button></div>'
    + '<section class="backup-restore"><h3>恢复到新目录</h3>'
    + '<p>输入一个绝对路径。目标目录必须为空；不会覆盖现有文件。</p>'
    + '<label for="backupRestoreDestination">恢复目录</label>'
    + '<input id="backupRestoreDestination" type="text" autocomplete="off" placeholder="例如 C:\\Users\\你的用户名\\Desktop\\GPU资产恢复">'
    + '<div class="backup-actions"><button type="button" class="tool-btn" id="backupRestorePreview">预览恢复</button>'
    + '<button type="button" class="tool-btn" id="backupRestoreRun" disabled>确认恢复</button></div>'
    + '<p id="backupRestoreStatus" role="status" aria-live="polite"></p></section>'
    + '<p id="backupActionStatus" role="status" aria-live="polite"></p>'
    + errorHtml
    + '<p class="state-note">安全边界：平台 Cookie、密码、Token、密钥和会话文件不进入备份。</p>'
    + '<p class="state-note">远端 GPU 主机同步：' + esc(remoteState) + '。' + esc(remoteMessage) + '</p></section>';
  var run = $('backupRunNow'), verify = $('backupVerify');
  if (run) run.addEventListener('click', function () {
    run.disabled = true;
    var status = $('backupActionStatus');
    if (status) status.textContent = '正在执行增量备份…';
    API.post('/api/backup/run', {}).then(function (result) {
      var payload = result && result.data ? result.data : result;
      var report = payload && payload.backup ? payload.backup : payload;
      if (status) {
        status.textContent = report && report.state === 'SUCCESS' ? '备份完成。'
          : report && report.state === 'EMPTY' ? '没有发现可备份的本地资产来源。'
          : report && report.state === 'PARTIAL' ? '备份部分完成；请检查错误列表。'
          : '备份未能确认完成。';
      }
      return API.get('/api/backup/status');
    }).then(function (fresh) {
      state.cache.backup = fresh;
      renderBackup(fresh);
    }).catch(function (error) {
      if (status) status.textContent = '备份失败：' + errMsg(error);
      run.disabled = false;
    });
  });
  if (verify) verify.addEventListener('click', function () {
    verify.disabled = true;
    var status = $('backupActionStatus');
    if (status) status.textContent = '正在校验备份文件 SHA-256…';
    API.post('/api/backup/verify', {}).then(function (result) {
      var report = result && result.data ? result.data : result;
      if (status) status.textContent = report && report.ok
        ? '校验通过：' + report.checked + ' 个文件。'
        : '校验未通过，请检查缺失或哈希不匹配的文件。';
    }).catch(function (error) {
      if (status) status.textContent = '校验失败：' + errMsg(error);
    }).finally(function () { verify.disabled = false; });
  });
  var restorePreview = $('backupRestorePreview');
  var restoreRun = $('backupRestoreRun');
  var restorePath = $('backupRestoreDestination');
  var restorePlan = null;
  if (restorePreview) restorePreview.addEventListener('click', function () {
    var destination = restorePath ? restorePath.value.trim() : '';
    restorePreview.disabled = true;
    if (restoreRun) restoreRun.disabled = true;
    var status = $('backupRestoreStatus');
    if (status) status.textContent = '正在校验备份清单和 SHA-256…';
    API.post('/api/backup/restore/preview', { destination: destination }).then(function (result) {
      var report = result && result.data ? result.data : result;
      restorePlan = report && report.ok ? { destination: destination, report: report } : null;
      if (status) status.textContent = report && report.ok
        ? '预览通过：' + report.files + ' 项备份对象，' + report.bytes + ' 字节。目标目录必须保持为空。'
        : '预览未通过：' + (report && report.failures && report.failures.length ? report.failures[0].error : '无法验证备份。');
      if (restoreRun) restoreRun.disabled = !restorePlan;
    }).catch(function (error) {
      restorePlan = null;
      if (status) status.textContent = '恢复预览失败：' + errMsg(error);
    }).finally(function () { restorePreview.disabled = false; });
  });
  if (restorePath) restorePath.addEventListener('input', function () {
    restorePlan = null;
    if (restoreRun) restoreRun.disabled = true;
  });
  if (restoreRun) restoreRun.addEventListener('click', function () {
    if (!restorePlan || !restorePath || restorePath.value.trim() !== restorePlan.destination) return;
    if (!window.confirm('确认恢复到指定的空目录？不会覆盖现有文件。')) return;
    restoreRun.disabled = true;
    var status = $('backupRestoreStatus');
    if (status) status.textContent = '正在恢复并校验备份资产…';
    API.post('/api/backup/restore', { destination: restorePlan.destination }).then(function (result) {
      var report = result && result.data ? result.data : result;
      if (status) status.textContent = report && report.ok
        ? '恢复完成：' + report.restored_files + ' 个文件，位置：' + report.destination
        : '恢复未能确认完成。';
      restorePlan = null;
    }).catch(function (error) {
      if (status) status.textContent = '恢复失败：' + errMsg(error);
      restoreRun.disabled = false;
    });
  });
}


function renderList(view) {
  if (state.currentView !== view) return;
  // M1 修复：flywheel/settings 的 API 返回对象（{R1,R2,R3,detail} / config 对象），
  // 不是 items 数组。旧版先过 itemsOf() 空判断，会永远 renderEmpty「暂无数据」。
  // 这两个视图直接走专用渲染，不经 itemsOf。
  if (view === 'platforms') { renderPlatformsHome(); return; }
  if (view === 'production') { renderProductionView(); return; }
  if (view === 'reproduction') { renderReproductionView(); return; }
  if (view === 'gallery') { renderGalleryView(); return; }
  if (view === 'flywheel') { renderFlywheel(state.cache[view], view); return; }
  if (view === 'settings') { renderSettings(state.cache[view], view); return; }
  if (view === 'projects') { renderProjectsHome(itemsOf(view)); return; }
  if (view === 'backup') { renderBackup(state.cache[view]); return; }

  var items = itemsOf(view);
  // 非经验视图的前端过滤（经验走后端 search）
  if (state.query && view !== 'experience') {
    var q = state.query.toLowerCase();
    items = items.filter(function (it) { return JSON.stringify(it).toLowerCase().indexOf(q) >= 0; });
  }
  if (!items.length) { renderEmpty(view); return; }

  var html = '';
  for (var i = 0; i < items.length; i++) {
    var it = items[i];
    var sel = state.selected[view] === (it.id || it.fp);
    html += renderCard(view, it, sel);
  }
  $('listPane').innerHTML = html;
  var cards = $('listPane').querySelectorAll('.card');
  for (var j = 0; j < cards.length; j++) {
    (function (idx) {
      cards[idx].addEventListener('click', function () {
        var list = visibleItems(view);
        state.selected[view] = list[idx] && (list[idx].id || list[idx].fp);
        renderList(view);
        renderDetail(view, list[idx]);
      });
    })(j);
  }
}

function visibleItems(view) {
  var items = itemsOf(view);
  if (state.query && view !== 'experience') {
    var q = state.query.toLowerCase();
    items = items.filter(function (it) { return JSON.stringify(it).toLowerCase().indexOf(q) >= 0; });
  }
  return items;
}

function badge(text, kind) {
  return '<span class="badge' + (kind ? ' is-' + kind : '') + '">' + esc(text) + '</span>';
}
function statusKind(s) {
  s = String(s || '').toLowerCase();
  if (/done|ok|success|完成|成功|best/.test(s)) return 'ok';
  if (/run|progress|进行|running/.test(s)) return 'warn';
  if (/fail|error|waste|失败|错误/.test(s)) return 'err';
  return '';
}

/* ---------- 平台首页：官方跳转，不采集第三方登录凭据 ---------- */
function renderPlatformsHome() {
  var t = {
    eyebrow:'欢迎使用', title:'先选择你的云 GPU 平台', intro:'选择你正在使用的平台。登录和费用都由平台官网处理。',
    privacy:'工作台不会收集你的平台密码，也不会代替平台登录。',
    main:'主要支持', amd:'AMD 国内平台', amdDesc:'国内云端算力入口，作为当前主要支持平台。',
    open:'前往官方平台', other:'其他平台', otherHint:'如果你已经在使用其他平台，可以从这里进入。',
    autodl:'云端 GPU 租用', runpod:'海外云端算力', amdGlobal:'全球云端算力', modelscope:'模型与创作资源',
    guide:'第一次使用？', guideText:'先在平台官网注册或登录，再回到工作台使用项目、工作流和作品审核功能。',
    projects:'进入我的项目', statusTitle:'工作台连接状态', service:'工作台服务', amdStatus:'AMD 接口状态',
    checking:'正在检查…', refresh:'重新检查', providerNote:'平台能力以实际接口返回为准；未验证不会显示为已连接。', pointsTitle:'资料与积分前置条件', pointsChecking:'正在读取…'
  };
  var h = '<div class="platform-home"><section class="platform-hero"><div class="platform-eyebrow">' + t.eyebrow + '</div>'
    + '<h2>' + t.title + '</h2><p>' + t.intro + '</p><div class="platform-privacy"><span aria-hidden="true">ⓘ</span>' + t.privacy + '</div></section>'
    + '<section class="platform-primary"><div class="platform-section-head"><h3>' + t.main + '</h3></div>'
    + '<article class="provider-card provider-card-primary"><div class="provider-symbol" aria-hidden="true">AMD</div>'
    + '<div class="provider-copy"><strong>' + t.amd + '</strong><p>' + t.amdDesc + '</p></div>'
    + '<a class="provider-action" href="https://developer.amd.com.cn/" target="_blank" rel="noopener noreferrer">' + t.open + cgwIcon('chevron-right') + '</a></article></section>'
    + '<section class="platform-secondary"><div class="platform-section-head"><h3>' + t.other + '</h3><span>' + t.otherHint + '</span></div><div class="provider-grid">'
    + '<a class="provider-card" href="https://www.autodl.com/login" target="_blank" rel="noopener noreferrer"><span class="provider-symbol">A</span><span class="provider-copy"><strong>AutoDL</strong><small>' + t.autodl + '</small></span>' + cgwIcon('chevron-right') + '</a>'
    + '<a class="provider-card" href="https://www.runpod.io/console/login" target="_blank" rel="noopener noreferrer"><span class="provider-symbol">R</span><span class="provider-copy"><strong>RunPod</strong><small>' + t.runpod + '</small></span>' + cgwIcon('chevron-right') + '</a>'
    + '<a class="provider-card" href="https://devcloud.amd.com/" target="_blank" rel="noopener noreferrer"><span class="provider-symbol">AMD</span><span class="provider-copy"><strong>' + t.amdGlobal + '</strong><small>AMD 全球开发云</small></span>' + cgwIcon('chevron-right') + '</a>'
    + '<a class="provider-card" href="https://www.modelscope.cn/" target="_blank" rel="noopener noreferrer"><span class="provider-symbol">MS</span><span class="provider-copy"><strong>魔搭社区</strong><small>' + t.modelscope + '</small></span>' + cgwIcon('chevron-right') + '</a></div></section>'
    + '<section class="platform-status" aria-live="polite"><div class="platform-status-head"><h3>' + t.statusTitle + '</h3>'
    + '<button type="button" class="tool-btn" id="platformStatusRefresh">' + t.refresh + '</button></div>'
    + '<div class="platform-status-grid"><div><span>' + t.service + '</span><strong id="homeServiceStatus">' + t.checking + '</strong></div>'
    + '<div><span>' + t.amdStatus + '</span><strong id="homeAmdStatus">' + t.checking + '</strong></div></div>'
    + '<p id="homeStatusNote">' + t.providerNote + '</p>'
    + '<div class="platform-prerequisites"><h4>' + t.pointsTitle + '</h4><p id="homePrerequisites">' + t.pointsChecking + '</p><ul id="homeActivities"></ul></div></section>'
    + '<section class="platform-help"><span class="platform-help-icon" aria-hidden="true">?</span><div><strong>' + t.guide + '</strong><p>' + t.guideText + '</p></div>'
    + '<button type="button" class="tool-btn" id="platformProjects">' + t.projects + cgwIcon('chevron-right') + '</button></section>'
    + '<p class="platform-footnote">云GPU开发工作台 · 第三方独立工具，平台账号、费用与服务由各平台负责。</p></div>';
  $('listPane').innerHTML = h;
  var projects = $('platformProjects');
  if (projects) projects.addEventListener('click', function () { loadView('projects', { clearQuery: true }); });
  var refresh = $('platformStatusRefresh');
  if (refresh) refresh.addEventListener('click', loadHomeStatus);
  loadHomeStatus();
}

function loadHomeStatus() {
  var button = $('platformStatusRefresh');
  var service = $('homeServiceStatus');
  var amd = $('homeAmdStatus');
  var note = $('homeStatusNote');
  if (!service || !amd) return;
  if (button) button.disabled = true;
  service.textContent = '正在检查…';
  amd.textContent = '正在检查…';
  API.get('/api/home/status').then(function (data) {
    if (!$('homeServiceStatus')) return;
    var s = data && data.service || {};
    var p = data && data.amd || {};
    var prereq = data && data.prerequisites || {};
    var prereqNode = $('homePrerequisites');
    var activitiesNode = $('homeActivities');
    service.textContent = s.ok
      ? '正常 · v' + (s.version || '—')
      : '异常';
    amd.textContent = p.verified
      ? '已验证 · ' + (p.status || 'OK')
      : '未验证 · ' + (p.status || 'UNKNOWN');
    if (note) {
      var reason = p.reason || '尚无真实连接验证。';
      note.textContent = reason;
    }
    if (prereqNode) {
      var profile = prereq.profile_complete;
      var pointsStatus = prereq.points_status || 'UNKNOWN';
      var profileText = profile === true ? '资料：已完成'
        : profile === false ? '资料：未完成，请打开 AMD 官网的个人资料页补齐后重新检查'
        : '资料：待确认，请先检查官方登录和 API 授权';
      var pointsText = typeof prereq.points === 'number'
        ? '积分：' + prereq.points
        : '积分：暂不可读取';
      prereqNode.textContent = profileText + ' · ' + pointsText + ' · ' + pointsStatus;
      if (typeof prereq.points === 'number' && prereq.points === 0) {
        prereqNode.textContent += '。查看下方平台活动，按平台规则完成后领取积分。';
      }
      if (prereq.reason) prereqNode.textContent += ' · ' + prereq.reason;
    }
    if (activitiesNode) {
      var acts = Array.isArray(prereq.activities) ? prereq.activities : [];
      activitiesNode.textContent = acts.map(function (item) {
        item = item || {};
        return [item.title || item.name || '', item.description || '', item.points != null ? String(item.points) : '', item.url || ''].filter(Boolean).join(' · ');
      }).join('；');
    }
  }).catch(function (err) {
    if (!$('homeServiceStatus')) return;
    service.textContent = '连接失败';
    amd.textContent = '无法读取';
    if (note) note.textContent = errMsg(err);
  }).finally(function () {
    if (button) button.disabled = false;
  });
}

/* ---------- MVP 项目作品首页：九宫格到项目作品到既有审核入口 ---------- */
function projectCover(project, index) {
  var batches = state.cache.batches && state.cache.batches.items || [];
  for (var i = 0; i < batches.length; i++) {
    if (String(batches[i].project || '') !== String(project.id || '')) continue;
    var media = mediaItems(batches[i]);
    if (media.length) {
      var first = media[0];
      if (typeof first === 'string') return first;
      if (first && (first.url || first.src || first.preview_url)) return first.url || first.src || first.preview_url;
    }
  }
  return project.cover || project.thumbnail || project.image || project.preview
    || placeholder(index, project.name || project.title || '未命名项目');
}
function projectCreateFormMarkup() {
  return '<section class="project-empty"><form id="projectCreateForm" class="project-create-form">'
    + '<label for="newProjectName">项目名称</label>'
    + '<input id="newProjectName" name="name" maxlength="80" required placeholder="例如：短剧第一季">'
    + '<button class="tool-btn" type="submit">创建项目</button>'
    + '<p id="projectCreateStatus" class="project-create-status" aria-live="polite"></p></form></section>';
}

function bindProjectCreateForm() {
  var form = $('projectCreateForm');
  if (!form) return;
  form.addEventListener('submit', function (event) {
    event.preventDefault();
    var input = $('newProjectName');
    var status = $('projectCreateStatus');
    var button = form.querySelector('button[type="submit"]');
    var name = input && input.value ? input.value.trim() : '';
    if (!name) {
      if (status) status.textContent = '请先填写项目名称。';
      if (input) input.focus();
      return;
    }
    if (button) button.disabled = true;
    if (status) status.textContent = '正在创建…';
    API.post('/api/projects', { name: name }).then(function () {
      loadView('projects', { first: false });
    }).catch(function (err) {
      if (status) status.textContent = '创建失败：' + errMsg(err);
      if (button) button.disabled = false;
    });
  });
}

function assistantPrerequisitesMarkup() {
  return '<section class="assistant-prereq-card"><div><strong>AI 助手 · 前置条件检查</strong>'
    + '<p id="assistantPrerequisites">正在检查资料、积分和授权状态…</p>'
    + '<ul id="assistantActivities"></ul></div><button type="button" class="tool-btn" id="assistantCheckRefresh">重新检查</button></section>';
}

function loadAssistantPrerequisites() {
  var node = $('assistantPrerequisites');
  if (!node) return;
  node.textContent = '正在读取可验证的资料与积分状态…';
  API.get('/api/home/status').then(function (data) {
    var p = data && data.prerequisites || {};
    var profile = p.profile_complete;
    var profileText = profile === true ? '资料已完成'
      : profile === false ? '资料未完成：请到 AMD 官网个人资料页补齐'
      : '资料状态待确认：检查官方登录和 API 授权';
    var pointsText = typeof p.points === 'number'
      ? '积分余额 ' + p.points
      : '积分暂不可读取';
    node.textContent = profileText + ' · ' + pointsText + ' · ' + (p.points_status || 'UNKNOWN');
    if (p.reason) node.textContent += ' · ' + p.reason;
    var list = $('assistantActivities');
    if (list) {
      var activities = Array.isArray(p.activities) ? p.activities : [];
      var activityText = [];
      for (var i = 0; i < activities.length; i++) {
        var item = activities[i] || {};
        activityText.push([item.title || item.name || '', item.description || '', item.points != null ? String(item.points) : ''].filter(Boolean).join(' · '));
      }
      if (!activityText.length && typeof p.points === 'number' && p.points === 0) {
        activityText.push('积分为 0：请查看平台官网的积分活动，按规则完成并领取。');
      }
      list.textContent = activityText.join('；');
    }
  }).catch(function () {
    node.textContent = '暂时无法读取。请自行在平台官网检查资料与积分，工作台不会代填或代领。';
  });
}

function renderProjectsHome(projects) {
  if (!state.cache.batches && !state.batchesForCoversLoading) {
    state.batchesForCoversLoading = true;
    API.get('/api/batches').then(function (data) {
      state.cache.batches = data || { items: [] };
      state.batchesForCoversLoading = false;
      if (state.currentView === 'projects' && !state.projectPage) renderProjectsHome(itemsOf('projects'));
    }).catch(function () { state.batchesForCoversLoading = false; });
  }
  $('workspace').classList.add('is-project-home');
  $('workspace').classList.remove('is-project-detail');
  if (!projects.length) {
    $('listPane').innerHTML = '<div class="project-home-head"><div><h2>我的作品</h2><p>创建第一个项目，作品会集中展示在这里。</p></div></div>'
      + assistantPrerequisitesMarkup() + projectCreateFormMarkup();
    bindProjectCreateForm();
    var emptyRefresh = $('assistantCheckRefresh');
    if (emptyRefresh) emptyRefresh.addEventListener('click', loadAssistantPrerequisites);
    loadAssistantPrerequisites();
    return;
  }
  var h = '<div class="project-home-head"><div><div class="eyebrow">创作空间</div><h2>我的作品</h2><p>选择一个项目，查看图片、视频并进入原有审核流程。</p></div><span class="project-count">' + projects.length + ' 个项目</span></div>' + assistantPrerequisitesMarkup() + projectCreateFormMarkup() + '<div class="project-grid">';
  for (var i = 0; i < projects.length; i++) {
    var p = projects[i] || {};
    var title = p.name || p.title || p.id || '未命名项目';
    h += '<button type="button" class="project-tile" data-project-index="' + i + '">'
      + '<span class="project-cover"><img src="' + esc(projectCover(p, i)) + '" alt="" loading="lazy"></span>'
      + '<span class="project-tile-body"><strong>' + esc(title) + '</strong>'
      + '<small>' + esc(p.status || '项目作品') + '</small></span></button>';
  }
  h += '</div>';
  $('listPane').innerHTML = h;
  bindProjectCreateForm();
  var assistantRefresh = $('assistantCheckRefresh');
  if (assistantRefresh) assistantRefresh.addEventListener('click', loadAssistantPrerequisites);
  loadAssistantPrerequisites();
  var cards = $('listPane').querySelectorAll('[data-project-index]');
  for (var j = 0; j < cards.length; j++) {
    (function (idx) {
      cards[idx].addEventListener('click', function () { openProject(projects[idx]); });
    })(j);
  }
}
function openProject(project) {
  if (!project || !project.id) return;
  state.projectPage = project;
  $('workspace').classList.remove('is-project-home');
  $('workspace').classList.add('is-project-detail');
  $('detailPane').innerHTML = '';
  $('listPane').innerHTML = '<div class="state-note">正在加载项目作品…</div><div class="skeleton"></div><div class="skeleton"></div>';
  $('viewTitle').textContent = project.name || project.title || '项目作品';
  API.get('/api/batches?project=' + encodeURIComponent(project.id))
    .then(function (data) {
      if (state.projectPage !== project) return;
      renderProjectWorks(project, data && data.items ? data.items : []);
    })
    .catch(function (err) {
      if (state.projectPage !== project) return;
      $('listPane').innerHTML = '<div class="state state-error">作品加载失败：' + esc(errMsg(err))
        + '<button type="button" class="retry-btn" id="projectRetry">重试</button></div>';
      var retry = $('projectRetry');
      if (retry) retry.addEventListener('click', function () { openProject(project); });
    });
}
function mediaItems(batch) {
  var list = batch.media || batch.images || batch.thumbs || batch.shots || [];
  return Array.isArray(list) ? list : [];
}
function renderProjectWorks(project, batches) {
  var name = project.name || project.title || project.id;
  var all = [];
  for (var i = 0; i < batches.length; i++) {
    var media = mediaItems(batches[i]);
    for (var j = 0; j < media.length; j++) {
      var item = media[j];
      if (typeof item === 'string') item = { url: item };
      if (!item || typeof item !== 'object') continue;
      all.push({ item: item, batch: batches[i] });
    }
  }
  var reviewBase = state.reviewBaseUrl || 'http://127.0.0.1:18201';
  var h = '<div class="project-detail-head"><button type="button" class="tool-btn" id="backProjects">' + cgwIcon('chevron-left') + ' 返回项目</button>' + '<div><div class="eyebrow">项目作品</div><h2>' + esc(name) + '</h2><p>' + batches.length + ' 个批次 · ' + all.length + ' 项作品</p></div></div>' + '<div class="review-actions"><a class="tool-btn" href="' + esc(reviewBase + '/#/gal') + '" target="_blank" rel="noopener noreferrer">打开原有审图审核' + cgwIcon('chevron-right') + '</a>' + '<a class="tool-btn" href="' + esc(reviewBase + '/#/vid') + '" target="_blank" rel="noopener noreferrer">打开原有审视频审核' + cgwIcon('chevron-right') + '</a></div><p class="review-note">审核页仍需在原有界面选择实例；当前没有可靠的项目与实例映射，暂不自动指定。</p>';
  if (!all.length) h += '<div class="state">该项目暂时没有可展示的图片或视频作品。</div>';
  else {
    h += '<div class="work-grid">';
    for (var k = 0; k < all.length; k++) {
      var m = all[k].item;
      var url = m.url || m.src || m.path || m.preview_url || '';
      var type = String(m.type || m.media_type || '').toLowerCase();
      var isVideo = type.indexOf('video') >= 0 || /\.(mp4|webm|mov|m4v)(\?|$)/i.test(url);
      h += '<article class="work-card" data-work-idx="' + k + '" tabindex="0" role="button" aria-label="放大查看 ' + esc(m.name || m.filename || '作品') + '"><div class="work-preview">';
      if (url && isVideo) h += '<video src="' + esc(url) + '" controls preload="metadata"></video>';
      else if (url) h += '<img src="' + esc(url) + '" alt="' + esc(m.name || name) + '" loading="lazy">';
      else h += '<div class="work-placeholder">作品预览不可用</div>';
      h += '</div><div class="work-meta"><strong>' + esc(m.name || m.filename || (isVideo ? '视频作品' : '图片作品')) + '</strong><small>' + esc(all[k].batch.name || all[k].batch.id || '作品批次') + ' · ' + esc(m.deleted_at ? '回收站' : (m.review_status === 'approved' ? '合格' : m.review_status === 'rejected' ? '不合格' : '待审核')) + '</small></div></article>';
    }
    h += '</div>';
  }
  $('listPane').innerHTML = h;
  var lbItems = all.map(function (entry, index) {
    var mm = entry.item;
    return Object.assign({}, mm, {
      url: mm.url || mm.src || mm.path || mm.preview_url || '',
      name: mm.name || mm.filename || '',
      batch: entry.batch.name || entry.batch.id || '',
      batchId: entry.batch.id || '',
      mediaId: mm._media_id || mm.media_id || mm.id || mm.file_id || '',
      projectId: project.id,
      reviewStatus: mm.review_status || 'unreviewed',
      deletedAt: mm.deleted_at || '',
      sequence: index + 1,
      mediaKind: String(mm.type || mm.media_type || '').toLowerCase()
    });
  });

  Array.prototype.forEach.call($('listPane').querySelectorAll('.work-card'), function (card) {
    function openCard() {
      var idx = parseInt(card.getAttribute('data-work-idx'), 10) || 0;
      if (lbItems[idx] && lbItems[idx].url) openLightbox(lbItems, idx);
    }
    card.addEventListener('click', openCard);
    card.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openCard(); }
    });
  });
  var back = $('backProjects');
  if (back) back.addEventListener('click', function () {
    state.projectPage = null;
    $('viewTitle').textContent = VIEWS.projects.title;
    renderProjectsHome(itemsOf('projects'));
  });
}


/* ---------- 素材库：统一调用 gallery.* 后端操作 ---------- */
var galleryViewState = { items: [], trash: [], groups: [], showTrash: false, query: '', busy: false };
var worksSelection = Object.create(null);
var worksStage = { stage: '', page: 1, limit: 12, total: 0, hasMore: false, items: [], error: null, loading: false, batchErrors: {}, batchStatus: '', batchStatusError: false };

function galleryOp(cmd, args) {
  return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
    if (!result || result.ok !== true) throw new Error((result && result.error) || '素材库操作失败');
    return result.data || {};
  });
}

var WORKS_STAGES = [
  ['', '全部'], ['unreviewed', '待审核'], ['approved', '合格'],
  ['rejected', '不合格'], ['asset', '素材'], ['recycle', '回收站']
];
function effectiveWorksPageSize() {
  var slots = window.innerWidth > 768 ? 12 : 9;
  var configured = window.__cgwLayout && window.__cgwLayout.grid ? Number(window.__cgwLayout.grid.page_size) : 12;
  if (!(configured >= 6 && configured <= 24)) configured = 12;
  return Math.min(configured, slots);
}
function worksRecordKey(rec) { return rec.mediaId || rec.galleryAssetId || ''; }
function worksRecordsFromBatches(rows) {
  var out = [];
  (rows || []).forEach(function (batch) {
    var entries = mediaItems(batch);
    entries.forEach(function (raw) {
      var item = typeof raw === 'string' ? { url: raw } : raw;
      if (!item || typeof item !== 'object') return;
      var url = item.url || item.src || item.path || item.preview_url || '';
      var stage = item.review_status || 'unreviewed';
      if (item.review_status === 'asset' || (item.kind === 'material' && stage === 'unreviewed')) stage = 'asset';
      out.push({
        url: url,
        name: item.name || item.filename || '未命名作品',
        prompt: item.prompt || '',
        batch: batch.name || batch.id || '',
        batchId: batch.id || '',
        projectId: batch.project_id || batch.project || '',
        mediaId: item._media_id || item.media_id || item.id || item.file_id || '',
        reviewStatus: stage,
        deletedAt: item.deleted_at || '',
        favorite: !!item.favorite,
        mediaKind: String(item.type || item.media_type || item.kind || '').toLowerCase()
      });
    });
  });
  return out;
}
function worksGalleryRecords(items, trash) {
  return (items || []).map(function (entry) {
    var meta = entry.metadata || {};
    return {
      url: trash ? '' : '/api/gallery/media/' + encodeURIComponent(entry.asset_id || ''),
      name: meta.title || entry.name || entry.rel || '未命名作品',
      prompt: meta.prompt || meta.description || '',
      batch: '', batchId: '', projectId: '', mediaId: '',
      galleryAssetId: entry.asset_id || entry.trash_id || '',
      reviewStatus: meta.review_status || 'unreviewed',
      deletedAt: trash ? (entry.deleted_at || '1') : '',
      favorite: !!meta.favorite,
      mediaKind: entry.kind || '',
      trashId: entry.trash_id || ''
    };
  });
}
function loadWorksStage(stage, pageArg) {
  var seq = (worksStage.requestSeq || 0) + 1;
  worksStage.requestSeq = seq;
  worksStage.stage = stage || '';
  worksStage.page = pageArg != null ? Math.max(1, Number(pageArg) || 1) : 1;
  worksStage.renderedPage = null;
  worksStage.batchStatus = '';
  worksStage.batchStatusError = false;
  worksStage.loading = true;
  worksStage.error = null;
  renderGalleryList();
  var q = state.query || '';
  galleryViewState.query = q;
  var request;
  if (worksStage.stage === 'recycle') {
    request = API.get('/api/batches?stage=recycle&page=' + worksStage.page + '&limit=' + effectiveWorksPageSize())
      .then(function (data) {
        worksStage.items = worksRecordsFromBatches(data.items);
        worksStage.total = data.total != null ? data.total : worksStage.items.length;
        worksStage.hasMore = !!data.hasMore;
      });
  } else if (worksStage.stage) {
    request = API.get('/api/batches?stage=' + encodeURIComponent(worksStage.stage)
      + '&page=' + worksStage.page + '&limit=' + effectiveWorksPageSize())
      .then(function (data) {
        worksStage.items = worksRecordsFromBatches(data.items);
        worksStage.total = data.total != null ? data.total : worksStage.items.length;
        worksStage.hasMore = !!data.hasMore;
      });
  } else {
    request = Promise.all([
      galleryOp('gallery.list', { limit: 1000, query: q }),
      galleryOp('gallery.stats', {}),
      galleryOp('gallery.favorite_group.list', {})
    ]).then(function (values) {
      galleryViewState.items = values[0].items || [];
      galleryViewState.stats = values[1] || {};
      galleryViewState.groups = values[2].items || [];
      worksStage.items = worksGalleryRecords(galleryViewState.items, false);
      worksStage.total = worksStage.items.length;
      worksStage.hasMore = false;
    });
  }
  return request.then(function () {
    if (seq !== worksStage.requestSeq) return;
    worksStage.loading = false;
    renderGalleryList();
  }).catch(function (err) {
    if (seq !== worksStage.requestSeq) return;
    worksStage.loading = false;
    worksStage.errorDetail = errMsg(err);
    worksStage.error = '没打开成功，检查一下服务是否在运行';
    renderGalleryList();
  });
}
function renderGalleryView() {
  $('workspace').classList.remove('is-project-home', 'is-project-detail');
  $('workspace').classList.add('is-works-home');
  worksStage.batchErrors = {};
  return loadWorksStage('');
}

function galleryLoadTrash() {
  return galleryOp('gallery.trash.list', {}).then(function (data) {
    galleryViewState.trash = data.items || [];
    return loadWorksStage('recycle');
  }).catch(function (err) {
    window.alert('回收站读取失败：' + errMsg(err));
    galleryViewState.showTrash = false;
    renderGalleryList();
  });
}

function submitWorksBatchAction(action) {
  var keys = Object.keys(worksSelection);
  if (!keys.length) return;
  var items = [], invalid = [];
  keys.forEach(function (key) {
    var rec = worksSelection[key];
    if (rec.projectId && rec.batchId && rec.mediaId) {
      items.push({ project_id: rec.projectId, batch_id: rec.batchId, media_id: rec.mediaId, action: action });
    } else {
      invalid.push(key);
    }
  });
  if (items.length > 100) {
    worksStage.batchStatus = '一次最多审核 100 件';
    worksStage.batchStatusError = true;
    renderGalleryList();
    return;
  }
  if (!items.length) {
    worksStage.batchStatus = '这一步需要你亲自点一下';
    worksStage.batchStatusError = true;
    renderGalleryList();
    return;
  }
  worksStage.batchStatus = '正在更新…';
  worksStage.batchStatusError = false;
  renderGalleryList();
  // 人工决策与批量审核禁止自动重试；207 部分成功时保留列表与逐条失败
  API.post('/api/project-media/batch-action', { items: items, reason: '' }).then(function (result) {
    var results = (result && result.results) || [];
    var failed = (result && result.failed) || 0;
    var succeeded = (result && result.succeeded) || 0;
    worksStage.batchErrors = {};
    results.forEach(function (entry) {
      if (entry.status !== 200) worksStage.batchErrors[entry.media_id] = '这次没处理完，列表里的内容都还在';
    });
    invalid.forEach(function (key) { worksStage.batchErrors[key] = '这一步需要你亲自点一下'; });
    if (failed > 0 || (result && result.ok === false)) {
      worksStage.batchStatus = '部分作品没处理成功，成功的已保存';
      worksStage.batchStatusError = true;
    } else {
      worksStage.batchStatus = '已处理 ' + succeeded + ' 件';
      worksStage.batchStatusError = false;
      keys.forEach(function (key) { if (!worksStage.batchErrors[key]) delete worksSelection[key]; });
    }
    renderGalleryList();
  }).catch(function (err) {
    var msg = errMsg(err);
    worksStage.batchStatus = /403|HUMAN_CONFIRMATION_REQUIRED|session/i.test(msg)
      ? '这一步需要你亲自点一下' : '这次没处理完，列表里的内容都还在';
    worksStage.batchStatusError = true;
    renderGalleryList();
  });
}

function renderGalleryList() {
  var stage = worksStage.stage || '';
  var slots = window.innerWidth > 768 ? 12 : 9;
  var perPage = effectiveWorksPageSize();
  var all = worksStage.items || [];
  var totalPages = worksStage.total > 0
    ? Math.max(1, Math.ceil(worksStage.total / perPage))
    : Math.max(1, Math.ceil(all.length / perPage));
  var page = clamp(worksStage.page || 1, 1, totalPages);
  worksStage.page = page;
  var items = all.slice((page - 1) * perPage, page * perPage);
  var selectedCount = Object.keys(worksSelection).length;
  var h = '<div class="works-heading"><h2>作品都在这里</h2><p>按阶段看，合格由你亲手定</p>'
    + '<button type="button" class="primary-cta" id="worksReviewCta">查看待审核</button></div>'
    + '<div class="works-stage-filter" id="worksStageFilter" role="group" aria-label="按阶段筛选作品">'
    + '<span class="stage-icon" aria-hidden="true">' + cgwIcon('sort') + '</span>';
  WORKS_STAGES.forEach(function (pair) {
    h += '<button type="button" class="cat-btn' + (stage === pair[0] ? ' is-active' : '') + '" data-stage="'
      + esc(pair[0]) + '"' + (stage === pair[0] ? ' aria-current="true"' : '') + '>' + pair[1] + '</button>';
  });
  h += '</div>'
    + '<div class="works-batch-bar" id="worksBatchBar">'
    + '<button type="button" class="tool-btn" id="worksSelectAll" aria-pressed="false" aria-label="全选当前页作品">'
    + cgwIcon('check') + ' 全选</button>'
    + '<span class="batch-status' + (worksStage.batchStatusError ? ' is-error' : '') + '" id="worksBatchStatus" role="status">'
    + esc(worksStage.batchStatus || ('已选 ' + selectedCount + ' 项')) + '</span>'
    + '<button type="button" class="tool-btn" id="worksBatchApprove" disabled>' + cgwIcon('check') + ' 合格</button>'
    + '<button type="button" class="tool-btn" id="worksBatchReject" disabled>' + cgwIcon('alert') + ' 不合格</button>'
    + '<button type="button" class="tool-btn" id="worksBatchClear" disabled>' + cgwIcon('close') + ' 取消选择</button>'
    + '</div>';
  if (worksStage.loading) {
    h += '<div class="works-state" role="status">正在打开作品…</div><div class="works-grid"></div>';
  } else if (worksStage.error) {
    h += '<div class="works-state state-error">' + esc(worksStage.error)
      + '<div><button type="button" class="tool-btn" id="worksRetry">再试一次</button></div></div><div class="works-grid"></div>';
  } else if (!items.length) {
    var emptyText = stage === 'recycle' ? '回收站是空的' : (stage ? '这个阶段还没有作品' : '还没有作品，先看看项目里的批次');
    h += '<div class="works-state">' + emptyText
      + (stage ? '<div><button type="button" class="tool-btn" id="worksClearFilter">清除筛选</button></div>' : '')
      + '</div><div class="works-grid"></div>';
  } else {
    h += '<div class="works-grid">';
    items.forEach(function (item) {
      var key = worksRecordKey(item);
      var isSel = !!worksSelection[key];
      var err = worksStage.batchErrors[key];
      var preview = item.mediaKind && item.mediaKind.indexOf('video') >= 0
        ? '<video class="works-media" controls preload="metadata" playsinline src="' + esc(item.url) + '"></video>'
        : (item.url ? '<img class="works-media" data-gallery-open="' + esc(key) + '" alt="'
          + esc(item.name) + '" src="' + esc(item.url) + '" loading="lazy">' : '<div class="works-media"></div>');
      h += '<article class="works-card' + (isSel ? ' is-selected' : '') + '">'
        + '<button type="button" class="tool-btn works-pick" data-works-pick="' + esc(key) + '"'
        + ' aria-pressed="' + (isSel ? 'true' : 'false') + '" aria-label="选择作品 ' + esc(item.name) + '">'
        + cgwIcon(isSel ? 'check' : 'plus') + '</button>'
        + preview + '<strong class="works-name">' + esc(item.name) + '</strong>'
        + (item.trashId ? '<button type="button" class="tool-btn" data-gallery-restore="' + esc(item.trashId) + '">'
          + cgwIcon('restore') + ' 恢复</button>' : '')
        + (err ? '<div class="works-card-error">' + esc(err) + '</div>' : '')
        + '</article>';
    });
    h += '</div>';
  }
  h += '<div class="works-pager" id="worksPager">'
    + '<button type="button" class="tool-btn" id="worksPrev" aria-label="上一页"' + (page <= 1 ? ' disabled' : '') + '>'
    + cgwIcon('chevron-left') + ' 上一页</button>'
    + '<span class="batch-status">第 ' + page + ' / ' + totalPages + ' 页</span>'
    + '<button type="button" class="tool-btn" id="worksNext" aria-label="下一页"'
    + ((!worksStage.hasMore && page >= totalPages) ? ' disabled' : '') + '>下一页' + cgwIcon('chevron-right') + '</button>'
    + '</div>';
  $('listPane').innerHTML = h;
  if (worksStage.renderedPage !== page) {
    $('listPane').scrollTop = 0;
    worksStage.renderedPage = page;
  }
  var cta = $('worksReviewCta');
  if (cta) cta.addEventListener('click', function () { loadWorksStage('unreviewed'); });
  Array.prototype.forEach.call($('listPane').querySelectorAll('[data-stage]'), function (btn) {
    btn.addEventListener('click', function () { loadWorksStage(btn.getAttribute('data-stage')); });
  });
  var retry = $('worksRetry');
  if (retry) retry.addEventListener('click', function () { loadWorksStage(stage); });
  var clear = $('worksClearFilter');
  if (clear) clear.addEventListener('click', function () { loadWorksStage(''); });
  var selAll = $('worksSelectAll');
  if (selAll) selAll.addEventListener('click', function () {
    var allCurrent = items.length && items.every(function (item) { return !!worksSelection[worksRecordKey(item)]; });
    items.forEach(function (item) {
      var key = worksRecordKey(item);
      if (!key) return;
      if (allCurrent) delete worksSelection[key];
      else worksSelection[key] = item;
    });
    renderGalleryList();
  });
  var approve = $('worksBatchApprove'), reject = $('worksBatchReject'), clearSel = $('worksBatchClear');
  var canBatch = selectedCount > 0 && selectedCount <= 100;
  if (approve) { approve.disabled = !canBatch; approve.addEventListener('click', function () { submitWorksBatchAction('approved'); }); }
  if (reject) { reject.disabled = !canBatch; reject.addEventListener('click', function () { submitWorksBatchAction('rejected'); }); }
  if (clearSel) {
    clearSel.disabled = selectedCount === 0;
    clearSel.addEventListener('click', function () { worksSelection = Object.create(null); worksStage.batchErrors = {}; renderGalleryList(); });
  }
  Array.prototype.forEach.call($('listPane').querySelectorAll('[data-works-pick]'), function (btn) {
    btn.addEventListener('click', function () {
      var key = btn.getAttribute('data-works-pick');
      if (worksSelection[key]) delete worksSelection[key];
      else worksSelection[key] = items.find(function (item) { return worksRecordKey(item) === key; }) || {};
      renderGalleryList();
    });
  });
  Array.prototype.forEach.call($('listPane').querySelectorAll('[data-gallery-restore]'), function (btn) {
    btn.addEventListener('click', function () {
      btn.disabled = true;
      galleryOp('gallery.restore', { trash_id: btn.getAttribute('data-gallery-restore') })
        .then(function () { return galleryLoadTrash(); })
        .catch(function (err) {
          btn.disabled = false;
          window.alert('恢复失败：' + errMsg(err));
        });
    });
  });
  Array.prototype.forEach.call($('listPane').querySelectorAll('[data-gallery-open]'), function (img) {
    img.addEventListener('click', function () {
      var lbItems = all.map(function (entry) {
        return { url: entry.url, name: entry.name, prompt: entry.prompt, batch: entry.batch,
          batchId: entry.batchId, projectId: entry.projectId, mediaId: entry.mediaId,
          galleryAssetId: entry.galleryAssetId, reviewStatus: entry.reviewStatus,
          deletedAt: entry.deletedAt, favorite: entry.favorite, mediaKind: entry.mediaKind };
      });
      var idx = lbItems.findIndex(function (entry) { return worksRecordKey(entry) === img.getAttribute('data-gallery-open'); });
      if (idx >= 0) openLightbox(lbItems, idx);
    });
  });
  var prev = $('worksPrev'), next = $('worksNext');
  if (prev) prev.addEventListener('click', function () {
    if (page <= 1) return;
    if (stage) loadWorksStage(stage, page - 1);
    else { worksStage.page = page - 1; renderGalleryList(); }
  });
  if (next) next.addEventListener('click', function () {
    if (worksStage.hasMore || page < totalPages) loadWorksStage(stage, page + 1);
  });
}

function renderCard(view, it, sel) {
  var title = it.name || it.title || it.id || it.fp || '(未命名)';
  var meta = '';
  if (it.id)   meta += '<span>ID ' + esc(it.id) + '</span>';
  if (it.fp)   meta += '<span>FP ' + esc(String(it.fp).slice(0, 16)) + '</span>';
  if (it.status) meta += badge(it.status, statusKind(it.status));
  if (it.source) meta += '<span>来源 ' + esc(it.source) + '</span>';
  if (it.phase_count != null) meta += '<span>阶段 ' + esc(it.phase_count) + '</span>';
  if (it.created_at) meta += '<span>' + esc(it.created_at) + '</span>';
  return '<button type="button" class="card' + (sel ? ' is-selected' : '') + '" aria-label="查看' + esc(title) + '">'
    + '<div class="card-title">' + esc(title) + '</div>'
    + '<div class="card-meta">' + meta + '</div>'
    + '</button>';
}

/* ---------- 详情渲染 ---------- */
function kv(rows) {
  var h = '<dl class="kv">';
  for (var i = 0; i < rows.length; i++) {
    h += '<dt>' + esc(rows[i][0]) + '</dt><dd>' + esc(rows[i][1]) + '</dd>';
  }
  return h + '</dl>';
}
function field(label, value) {
  return '<div class="field"><div class="field-label">' + esc(label) + '</div>'
    + '<div class="field-value">' + esc(value) + '</div></div>';
}

function renderDetail(view, it) {
  if (!it) return;
  var h = '<div class="detail-head"><div><h2>' + esc(it.name || it.title || it.id || it.fp || '详情') + '</h2>'
    + '<div class="detail-sub">' + esc(VIEWS[view].title) + ' · 详情</div></div></div>';

  if (view === 'projects') {
    h += kv([['ID', it.id], ['名称', it.name], ['状态', it.status], ['创建时间', it.created_at]]);
    h += '<div class="detail-section"><h3>关联批次</h3>'
      + '<button type="button" class="tool-btn" id="goBatches" aria-label="查看该项目的批次">查看批次' + cgwIcon('chevron-right') + '</button></div>';
  } else if (view === 'batches') {
    h += kv([['ID', it.id], ['所属项目', it.project], ['名称', it.name], ['状态', it.status], ['镜头数', it.shot_count]]);
    var imgs = it.images || it.thumbs || it.shots || [];
    if (!imgs.length) imgs = [0, 1, 2, 3].map(function (n) { return placeholder(n, (it.name || '批次') + ' #' + (n + 1)); });
    h += '<div class="detail-section"><h3>图库（点击放大）</h3>' + renderGallery(imgs, it.name || '批次') + '</div>';
  } else if (view === 'experience') {
    h += kv([['编号', it.id], ['来源', it.source], ['标签', (it.tags || []).join('、')]]);
    h += '<div class="detail-section"><h3>经验卡</h3>'
      + field('现象', it.symptom)
      + field('根因', it.root_cause)
      + field('探针', it.probe)
      + field('修法', it.fix) + '</div>';
  } else if (view === 'recipes') {
    h += kv([['指纹', it.fp], ['名称', it.name], ['模型', it.model], ['步数', it.steps],
      ['CFG', it.cfg], ['分辨率', it.resolution], ['adj_mean', it.adj_mean], ['来源', it.source]]);
    h += '<div class="detail-section"><h3>判决</h3>' + badge(it.verdict || '未判', statusKind(it.verdict)) + '</div>';
  } else if (view === 'workflows') {
    h += kv([['ID', it.id], ['名称', it.name], ['阶段数', it.phase_count]]);
    var phases = it.phases || [];
    if (!phases.length && it.id) {
      // 主区列表只给摘要，点详情时尝试拉 /api/workflow/<id> 补齐六字段
      API.get('/api/workflow/' + encodeURIComponent(it.id))
        .then(function (full) { renderDetail(view, full); })
        .catch(function (err) {
          // 复位 loading + 错误态 + 重试按钮（详情补充请求同样守三态）
          setLoading(view, false);
          $('detailPane').innerHTML = '<div class="state state-error">详情加载失败：' + esc(errMsg(err))
            + '<button type="button" class="retry-btn" id="detailRetry" aria-label="重试加载详情">' + cgwIcon('refresh') + ' 再试一次</button></div>';
          var rb = $('detailRetry');
          if (rb) rb.addEventListener('click', function () { renderDetail(view, it); });
        });
      h += '<div class="detail-section"><div class="state-note">正在加载阶段详情…</div></div>';
    } else {
      var sec = '<div class="detail-section"><h3>阶段（六字段）</h3>';
      for (var p = 0; p < phases.length; p++) {
        var ph = phases[p];
        sec += '<div class="field"><div class="field-label">' + esc(ph.title || ('阶段 ' + (p + 1))) + '</div>'
          + '<div class="field-value">'
          + '做：' + esc(ph.do || '—') + '\n'
          + '命令：' + esc(ph.command || '—') + '\n'
          + '期望：' + esc(ph.expect || '—') + '\n'
          + '判据：' + esc(ph.judge || '—') + '\n'
          + '失败处置：' + esc(ph.on_fail || '—')
          + '</div></div>';
      }
      h += sec + '</div>';
    }
  } else if (view === 'settings') {
    var rows = [];
    Object.keys(it).forEach(function (k) { rows.push([k, it[k]]); });
    h += kv(rows);
  }
  $('detailPane').innerHTML = h;

  var gb = $('goBatches');
  if (gb) gb.addEventListener('click', function () {
    state.batchProject = it.id;
    loadView('batches', { clearQuery: true });
  });
}

function renderSettings(data, view) {
  var d = data || {};
  $('workspace').classList.remove('is-project-home', 'is-project-detail');
  var rows = Object.keys(d).map(function (k) {
    var v = d[k];
    // token 由运行态注入，界面只显示是否配置，不回显明文
    if (/token|key|secret|password/i.test(k) && v) v = '***（已配置）';
    return [k, v];
  });
  $('listPane').innerHTML = rows.length
    ? '<div class="rate-grid"><div class="rate-card"><div class="rate-label">运行配置</div>'
      + '<div class="rate-value">' + rows.length + ' 项</div></div></div>'
    : '<div class="state">暂无' + esc(VIEWS[view].title) + '数据</div>';
  $('detailPane').innerHTML = '<div class="detail-head"><div><h2>偏好与平台入口</h2>'
    + '<div class="detail-sub">平台登录在官方站点完成；工作台不采集或代管这些站点的登录凭据。</div></div></div>'
    + '<div class="preference-row"><span>界面语言</span><button type="button" class="tool-btn" id="settingsLang">中文</button></div>'
    + '<div class="preference-row"><span>外观</span><button type="button" class="tool-btn" id="settingsTheme">' + (state.theme === 'dark' ? '深色' : '浅色') + '</button></div>'
    + '<div class="preference-row"><span>作品区水印</span><span class="preference-controls">'
    + '<button type="button" class="tool-btn" id="settingsWatermarkToggle" aria-pressed="' + (watermarkState.enabled ? 'true' : 'false') + '">'
    + (watermarkState.enabled ? '显示' : '关闭') + '</button>'
    + '<input type="range" id="settingsWatermarkOpacity" min="0" max="0.20" step="0.01" value="' + watermarkState.opacity.toFixed(2) + '" aria-label="水印透明度">'
    + '<span id="settingsWatermarkValue">' + Math.round(watermarkState.opacity * 100) + '%</span></span></div>'
    + '<div class="preference-row"><span class="detail-sub" id="settingsWatermarkStatus" role="status"></span></div>'
    + '<h3 class="settings-section-title">官方平台登录入口</h3><div class="platform-links">'
    + '<a class="platform-link" href="https://developer.amd.com.cn/" target="_blank" rel="noopener noreferrer"><strong>AMD 云开发平台 · 中国</strong><small>官方登录与账户管理' + cgwIcon('chevron-right') + '</small></a>'
    + '<a class="platform-link" href="https://devcloud.amd.com/" target="_blank" rel="noopener noreferrer"><strong>AMD 全球开发云 · 海外</strong><small>官方登录' + cgwIcon('chevron-right') + '</small></a>'
    + '<a class="platform-link" href="https://www.autodl.com/login" target="_blank" rel="noopener noreferrer"><strong>AutoDL</strong><small>官方登录' + cgwIcon('chevron-right') + '</small></a>'
    + '<a class="platform-link" href="https://www.runpod.io/console/login" target="_blank" rel="noopener noreferrer"><strong>RunPod</strong><small>官方登录' + cgwIcon('chevron-right') + '</small></a>'
    + '<a class="platform-link" href="https://www.modelscope.cn/" target="_blank" rel="noopener noreferrer"><strong>魔搭社区</strong><small>官方登录' + cgwIcon('chevron-right') + '</small></a></div>'
    + '<h3 class="settings-section-title">运行配置（只读）</h3>' + kv(rows);
  var sl = $('settingsLang'), st = $('settingsTheme');
  if (sl) sl.addEventListener('click', toggleLanguage);
  if (st) st.addEventListener('click', toggleTheme);
  var wmToggle = $('settingsWatermarkToggle'), wmOpacity = $('settingsWatermarkOpacity');
  var wmValue = $('settingsWatermarkValue'), wmStatus = $('settingsWatermarkStatus');
  if (wmToggle) wmToggle.addEventListener('click', function () {
    watermarkState.enabled = !watermarkState.enabled;
    wmToggle.setAttribute('aria-pressed', watermarkState.enabled ? 'true' : 'false');
    wmToggle.textContent = watermarkState.enabled ? '显示' : '关闭';
    saveWatermarkPreference(); applyWatermark();
    syncWatermarkLayout(watermarkState.enabled, wmStatus);
  });
  if (wmOpacity) wmOpacity.addEventListener('input', function () {
    watermarkState.opacity = clamp(Number(wmOpacity.value) || 0, 0, 0.20);
    if (wmValue) wmValue.textContent = Math.round(watermarkState.opacity * 100) + '%';
    saveWatermarkPreference(); applyWatermark();
  });
}

function renderFlywheel(data, view) {
  var d = data || {};
  var rates = [['R1 经验复用率', d.R1], ['R2 决策改变率', d.R2], ['R3 避坑率', d.R3]];
  var h = '<div class="rate-grid">';
  for (var i = 0; i < rates.length; i++) {
    var val = rates[i][1];
    var pct = (val === 'UNMEASURED' || val == null) ? '未测得' : String(val);
    h += '<div class="rate-card"><div class="rate-label">' + esc(rates[i][0]) + '</div>'
      + '<div class="rate-value">' + esc(pct) + '</div></div>';
  }
  h += '</div>';
  $('listPane').innerHTML = h;
  var dd = d.detail || {};
  var rows = [];
  Object.keys(dd).forEach(function (k) { rows.push([k, dd[k]]); });
  $('detailPane').innerHTML = '<div class="detail-head"><div><h2>复利三率</h2>'
    + '<div class="detail-sub">consume 事件驱动 · 分母为 0 报 UNMEASURED 不假绿</div></div></div>'
    + kv(rows);
}

/* ---------- 占位图（离线 data URI，零外链） ---------- */
function placeholder(seed, label) {
  var hues = [210, 265, 160, 25, 330];
  var h = hues[Math.abs(seed) % hues.length];
  var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="640">'
    + '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    + '<stop offset="0" stop-color="hsl(' + h + ',45%,32%)"/>'
    + '<stop offset="1" stop-color="hsl(' + ((h + 40) % 360) + ',45%,14%)"/>'
    + '</linearGradient></defs><rect width="640" height="640" fill="url(#g)"/>'
    + '<text x="320" y="330" fill="#e6edf5" font-size="34" font-family="sans-serif" text-anchor="middle">'
    + esc(label) + '</text></svg>';
  return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
}
function renderGallery(imgs, title) {
  var h = '<div class="gallery">';
  for (var i = 0; i < imgs.length; i++) {
    h += '<button type="button" class="thumb" data-idx="' + i + '" aria-label="放大第' + (i + 1) + '张图">'
      + '<img src="' + esc(imgs[i]) + '" alt="' + esc(title) + ' 图' + (i + 1) + '" loading="lazy"></button>';
  }
  h += '</div>';
  return h;
}

/* ---------- 灯箱：wheel + touch（pinch + pan）双通道 ---------- */
var lb = { scale: 1, tx: 0, ty: 0, mode: '', imgs: [], idx: 0, last: null, pin: null, returnFocus: null };
function lbApply() {
  var transform = 'translate(' + lb.tx + 'px,' + lb.ty + 'px) scale(' + lb.scale + ')';
  $('lbImg').style.transform = transform;
  if ($('lbVideo')) $('lbVideo').style.transform = transform;
}
function lbReset() { lb.scale = 1; lb.tx = 0; lb.ty = 0; lbApply(); }
function performProjectMediaAction(action) {
  var cur = lb.imgs[lb.idx] || {};
  if (cur.galleryAssetId) {
    var op = action === 'soft_delete'
      ? galleryOp('gallery.trash', { asset_id: cur.galleryAssetId })
      : galleryOp('gallery.meta', { asset_id: cur.galleryAssetId, updates: { review_status: action } });
    op.then(function () { closeLightbox(); renderGalleryView(); })
      .catch(function (err) { window.alert('操作未完成：' + errMsg(err)); });
    return;
  }
  if (!cur.projectId || !cur.batchId || !cur.mediaId) {
    window.alert('当前作品缺少稳定身份，已阻止操作。请刷新作品列表后重试。');
    return;
  }
  var buttons = ['lbApprove', 'lbReject', 'lbDelete', 'lbRestore'].map(function (id) { return $(id); }).filter(Boolean);
  buttons.forEach(function (button) { button.disabled = true; });
  API.post('/api/project-media/action', {
    project_id: cur.projectId, batch_id: cur.batchId,
    media_id: cur.mediaId, action: action
  }).then(function () {
    return API.get('/api/batches?project=' + encodeURIComponent(cur.projectId));
  }).then(function (data) {
    var project = state.projectPage;
    if (!project || project.id !== cur.projectId) return;
    var rows = data && data.items ? data.items : [];
    renderProjectWorks(project, rows);
    var nextItems = [];
    rows.forEach(function (batch) {
      mediaItems(batch).forEach(function (raw) {
        var item = typeof raw === 'string' ? { url: raw } : raw;
        if (!item || typeof item !== 'object') return;
        nextItems.push(Object.assign({}, item, {
          url: item.url || item.src || item.path || item.preview_url || '',
          name: item.name || item.filename || '',
          batch: batch.name || batch.id || '',
          batchId: batch.id || '',
          mediaId: item._media_id || item.media_id || item.id || item.file_id || '',
          projectId: project.id,
          reviewStatus: item.review_status || 'unreviewed',
          deletedAt: item.deleted_at || '',
          mediaKind: String(item.type || item.media_type || '').toLowerCase()
        }));
      });
    });
    var nextIndex = nextItems.findIndex(function (item) { return item.mediaId === cur.mediaId; });
    if (nextIndex >= 0) openLightbox(nextItems, nextIndex);
  }).catch(function (error) {
    window.alert('操作未完成：' + errMsg(error));
    buttons.forEach(function (button) { button.disabled = false; });
  });
}
function lightboxEngineContext(cur) {
  cur = cur || {};
  return {
    inst: cur.inst || cur.instance || cur.instance_id || '',
    rel: cur.rel || cur.relative_path || cur.path || '',
    id: cur.id || cur.mediaId || '',
    prefix: cur.prefix || ''
  };
}
var lbLastEngineAction = null;
function setLightboxActionStatus(message, isUnknown) {
  var status = $('lbActionStatus');
  if (!status) return;
  status.textContent = message || '';
  status.classList.toggle('is-unknown', !!isUnknown);
  if (isUnknown) {
    var plain = String(message || '').replace(/^UNKNOWN[：:]\s*/, '');
    status.innerHTML = cgwIcon('alert') + ' <span class="lb-status-tag">UNKNOWN</span> ' + esc(plain);
  }
  var retry = $('lbStatusRetry');
  if (retry) retry.hidden = !isUnknown;
}
function runLightboxEngineAction(command, extra, button, successMessage) {
  var cur = lb.imgs[lb.idx] || {};
  var identity = lightboxEngineContext(cur);
  lbLastEngineAction = { command: command, extra: extra || {}, button: button || null, successMessage: successMessage };
  if (!identity.inst || !identity.rel) {
    setLightboxActionStatus('UNKNOWN：当前作品缺少实例或原始文件标识，暂不能再生成或微调', true);
    return Promise.resolve(null);
  }
  var args = Object.assign({}, identity, extra || {});
  if (button) button.disabled = true;
  setLightboxActionStatus('正在确认执行端…');
  // ADR-005 / M-01：提交前执行端预检，未 READY 时只报 UNKNOWN，绝不发 variants/adjust
  return API.post('/api/op', {
    cmd: 'engine.get',
    args: { inst: identity.inst, id: identity.id || identity.rel }
  }).then(function (preflight) {
    var data = (preflight && preflight.data) || {};
    if (!preflight || preflight.ok !== true || data.status !== 'READY' || data.implemented === false) {
      setLightboxActionStatus('UNKNOWN：执行端暂不可用，未提交请求', true);
      return null;
    }
    setLightboxActionStatus('正在提交给 AI 执行端…');
    return API.post('/api/op', { cmd: command, args: args }).then(function (result) {
      if (!result || result.ok !== true) {
        var detail = result && result.error ? result.error : '执行端未确认受理';
        throw new Error(detail);
      }
      setLightboxActionStatus(successMessage || '已提交，稍后回到作品库');
      return result.data || {};
    });
  }).catch(function (error) {
    setLightboxActionStatus('这次没处理完，列表里的内容都还在');
    return null;
  }).finally(function () {
    if (button) button.disabled = false;
  });
}
function requestLightboxVariants() {
  var cur = lb.imgs[lb.idx] || {};
  var identity = lightboxEngineContext(cur);
  var count = parseInt(($('lbVariantsCount') || {}).value, 10);
  if (!identity.inst || !identity.rel) {
    setLightboxActionStatus('UNKNOWN：当前作品缺少实例或原始文件标识，暂不能再生成或微调', true);
    return Promise.resolve(null);
  }
  if (!(count >= 1 && count <= 20)) {
    setLightboxActionStatus('再生成数量必须是 1–20 张');
    return Promise.resolve(null);
  }
  var seeds = [], usedSeeds = Object.create(null);
  while (seeds.length < count) {
    var seed = Math.floor(Math.random() * 4294967296);
    if (usedSeeds[seed]) continue;
    usedSeeds[seed] = true;
    seeds.push(seed);
  }
  return runLightboxEngineAction('engine.variants', { seeds: seeds, n: count },
    $('lbGenerateVariants'), '已提交 ' + count + ' 张变体请求，稍后回到作品库');
}
function requestLightboxAdjust() {
  var cur = lb.imgs[lb.idx] || {};
  var prompt = String(($('lbAdjustText') || {}).value || '').trim();
  if (!prompt) {
    setLightboxActionStatus('请先写下希望调整的内容');
    return Promise.resolve(null);
  }
  return runLightboxEngineAction('engine.adjust', { prompt: prompt },
    $('lbAdjust'), '已提交微调请求，稍后回到作品库');
}

function lbShow() {
  setLightboxActionStatus('');
  var cur = lb.imgs[lb.idx] || {};
  if (typeof cur === 'string') cur = { url: cur };
  var isVideo = (cur.mediaKind && cur.mediaKind.indexOf('video') >= 0)
    || /\.(mp4|webm|mov|m4v)(\?|$)/i.test(cur.url || '');
  var videoEl = $('lbVideo');
  var imageEl = $('lbImg');
  if (isVideo && videoEl) {
    imageEl.hidden = true;
    videoEl.hidden = false;
    if (videoEl.src !== cur.url) {
      if (typeof videoEl.pause === 'function') videoEl.pause();
      videoEl.src = cur.url || '';
      if (typeof videoEl.load === 'function') videoEl.load();
    }
  } else {
    if (videoEl) {
      if (typeof videoEl.pause === 'function') videoEl.pause();
      videoEl.hidden = true;
    }
    imageEl.hidden = false;
    imageEl.src = cur.url || '';
  }
  var kindLabel = isVideo ? '视频预览' : '图片预览';
  $('lbTitle').textContent = cur.name || kindLabel;
  var sequence = (lb.idx + 1) + ' / ' + lb.imgs.length;
  var info = [sequence, cur.batch, cur.seed != null ? 'Seed ' + cur.seed : '', cur.mediaId ? 'ID ' + cur.mediaId : ''].filter(Boolean).join(' · ');
  var infoEl = $('lbInfo');
  if (infoEl) infoEl.textContent = info;
  var promptEl = $('lbPrompt');
  if (promptEl) promptEl.textContent = typeof cur.prompt === 'string' ? cur.prompt : '';
  var copyBtn = $('lbCopyPrompt');
  if (copyBtn) {
    copyBtn.disabled = !(typeof cur.prompt === 'string' && cur.prompt.trim());
    copyBtn.title = copyBtn.disabled ? '当前作品没有可复制的提示词' : '复制当前作品提示词';
  }
  var metaEl = $('lbMeta');
  if (metaEl) {
    var params = cur.params && typeof cur.params === 'object' ? cur.params : {};
    var meta = [];
    ['model', 'width', 'height', 'steps', 'cfg', 'seed', 'sampler', 'scheduler'].forEach(function (key) {
      var value = params[key] != null ? params[key] : cur[key];
      if (value != null && value !== '') meta.push(key + ': ' + value);
    });
    metaEl.textContent = meta.join(' · ');
  }
  var approveBtn = $('lbApprove'), rejectBtn = $('lbReject');
  var deleteBtn = $('lbDelete'), restoreBtn = $('lbRestore');
  var engineIdentity = lightboxEngineContext(cur);
  var canUseEngine = !!(engineIdentity.inst && engineIdentity.rel && !cur.deletedAt && !isVideo);
  var hasIdentity = !!((cur.projectId && cur.batchId && cur.mediaId) || cur.galleryAssetId);
  var variantsBtn = $('lbGenerateVariants'), adjustBtn = $('lbAdjust');
  var variantsCount = $('lbVariantsCount'), adjustText = $('lbAdjustText');
  if (variantsCount) {
    variantsCount.disabled = !canUseEngine;
    var countLabel = typeof document.querySelector === 'function'
      ? document.querySelector('label[for="lbVariantsCount"]') : null;
    if (countLabel) countLabel.disabled = !canUseEngine;
  }
  if (adjustText) adjustText.disabled = !canUseEngine;
  if (variantsBtn) {
    variantsBtn.disabled = !canUseEngine;
    variantsBtn.title = canUseEngine ? '将当前作品交给 AI 执行端，按原图生成多个变体' : '需要当前作品具备实例和原始文件标识';
  }
  if (adjustBtn) {
    adjustBtn.disabled = !canUseEngine;
    adjustBtn.title = canUseEngine ? '把大白话微调要求交给 AI 执行端' : '需要当前作品具备实例和原始文件标识';
  }
  if (!canUseEngine) {
    var reasonText = isVideo
      ? '视频暂不支持再生成或微调'
      : '当前作品缺少实例或原始文件标识，暂不能再生成或微调';
    setLightboxActionStatus('UNKNOWN：' + reasonText, true);
  }
  var favBtn = $('lbFav'), selectedBtn = $('lbSelected'), recycleBtn = $('lbRecycle');
  var favActive = !!cur.favorite || !!cur.isFavorite;
  var selectedActive = !!worksSelection[cur.mediaId || cur.galleryAssetId || ''];
  if (favBtn) {
    favBtn.disabled = !hasIdentity || !!cur.deletedAt;
    favBtn.setAttribute('aria-pressed', favActive ? 'true' : 'false');
    favBtn.innerHTML = cgwIcon(favActive ? 'check' : 'plus') + ' <span class="lb-btn-label">' + (favActive ? '已收藏' : '收藏') + '</span>';
  }
  if (selectedBtn) {
    selectedBtn.disabled = !hasIdentity || !!cur.deletedAt;
    selectedBtn.setAttribute('aria-pressed', selectedActive ? 'true' : 'false');
    selectedBtn.title = selectedActive ? '已选定这件作品' : '标记这件作品';
  }
  if (recycleBtn) {
    recycleBtn.disabled = !hasIdentity || !!cur.deletedAt;
    recycleBtn.title = cur.deletedAt ? '已删除的作品不能重复删除' : '移入回收站';
  }
  var downloadBtn = $('lbDownload');
  if (downloadBtn) { downloadBtn.href = cur.url || '#'; downloadBtn.setAttribute('download', cur.name || ''); }
  if (approveBtn) approveBtn.disabled = !hasIdentity || !!cur.deletedAt || cur.reviewStatus === 'approved';
  if (rejectBtn) rejectBtn.disabled = !hasIdentity || !!cur.deletedAt || cur.reviewStatus === 'rejected';
  if (deleteBtn) deleteBtn.disabled = !hasIdentity || !!cur.deletedAt;
  if (restoreBtn) {
    restoreBtn.hidden = !cur.deletedAt;
    restoreBtn.disabled = !hasIdentity || !cur.deletedAt;
  }
  var prev = $('lbPrev'), next = $('lbNext');
  if (prev) prev.disabled = lb.imgs.length < 2;
  if (next) next.disabled = lb.imgs.length < 2;
  lbReset();
}
function lbStep(delta) {
  if (!lb.imgs.length) return;
  lb.idx = (lb.idx + delta + lb.imgs.length) % lb.imgs.length;
  lbShow();
}
function openLightbox(imgs, idx) {
  lb.returnFocus = document.activeElement;
  lb.imgs = imgs; lb.idx = idx || 0;
  lbShow();
  $('lightbox').hidden = false;
  $('lbClose').focus();
}
function closeLightbox() {
  $('lightbox').hidden = true;
  lbReset();
  if (lb.returnFocus && typeof lb.returnFocus.focus === 'function') lb.returnFocus.focus();
  lb.returnFocus = null;
}
function dist(a, b) { return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); }
function midpoint(a, b) { return { x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 }; }

function initLightbox() {
  var stage = $('lbStage');
  var img = $('lbImg');

  // 桌面：滚轮缩放
  stage.addEventListener('wheel', function (e) {
    e.preventDefault();
    var f = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    lb.scale = clamp(lb.scale * f, 1, 6);
    lbApply();
  }, { passive: false });

  // 手机：touchstart / touchmove 双指 pinch + 单指 pan（与 CSS touch-action:none 一致）
  stage.addEventListener('touchstart', function (e) {
    if (e.touches.length === 1) {
      lb.mode = 'pan';
      lb.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    } else if (e.touches.length >= 2) {
      lb.mode = 'pinch';
      lb.pin = { dist: dist(e.touches[0], e.touches[1]), mid: midpoint(e.touches[0], e.touches[1]),
                 scale: lb.scale, tx: lb.tx, ty: lb.ty };
    }
  }, { passive: false });

  stage.addEventListener('touchmove', function (e) {
    e.preventDefault();
    if (lb.mode === 'pan' && e.touches.length === 1) {
      lb.tx += e.touches[0].clientX - lb.last.x;
      lb.ty += e.touches[0].clientY - lb.last.y;
      lb.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
      lbApply();
    } else if (lb.mode === 'pinch' && e.touches.length >= 2) {
      var d = dist(e.touches[0], e.touches[1]);
      var s = clamp(lb.pin.scale * d / (lb.pin.dist || 1), 1, 6);
      var m = midpoint(e.touches[0], e.touches[1]);
      lb.scale = s;
      lb.tx = lb.pin.tx + (m.x - lb.pin.mid.x);
      lb.ty = lb.pin.ty + (m.y - lb.pin.mid.y);
      lbApply();
    }
  }, { passive: false });

  stage.addEventListener('touchend', function (e) {
    // 松手后保持当前变换；若还剩一根手指，从 pinch 平滑切回 pan
    lb.mode = e.touches.length === 1 ? 'pan' : '';
    if (e.touches.length === 1) lb.last = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    lb.pin = null;
  });

  // 桌面鼠标拖拽 pan（增强，非必需通道）
  var dragging = false, mx = 0, my = 0;
  stage.addEventListener('mousedown', function (e) {
    dragging = true; mx = e.clientX; my = e.clientY; stage.classList.add('is-grabbing');
  });
  window.addEventListener('mouseup', function () { dragging = false; stage.classList.remove('is-grabbing'); });
  window.addEventListener('mousemove', function (e) {
    if (!dragging) return;
    lb.tx += e.clientX - mx; lb.ty += e.clientY - my;
    mx = e.clientX; my = e.clientY; lbApply();
  });

  if ($('lbZoomIn')) $('lbZoomIn').addEventListener('click', function () { lb.scale = clamp(lb.scale * 1.25, 1, 6); lbApply(); });
  if ($('lbZoomOut')) $('lbZoomOut').addEventListener('click', function () { lb.scale = clamp(lb.scale / 1.25, 1, 6); lbApply(); });
  if ($('lbReset')) $('lbReset').addEventListener('click', lbReset);
  var copyPromptBtn = $('lbCopyPrompt');
  if (copyPromptBtn) copyPromptBtn.addEventListener('click', function () {
    var cur = lb.imgs[lb.idx] || {};
    var prompt = typeof cur.prompt === 'string' ? cur.prompt : '';
    if (!prompt.trim()) return;
    var copied = false;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(prompt).then(function () {
        copyPromptBtn.textContent = '已复制';
        setTimeout(function () { copyPromptBtn.textContent = '复制提示词'; }, 1200);
      }).catch(function () {
        copyPromptBtn.textContent = '复制失败，请手动选择提示词';
      });
      return;
    }
    var field = $('lbPrompt');
    if (field && document.createRange && window.getSelection) {
      var range = document.createRange();
      range.selectNodeContents(field);
      var selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      copyPromptBtn.textContent = '已选中，请复制';
    } else {
      copyPromptBtn.textContent = '请手动选择提示词';
    }
  });
  var variantsButton = $('lbGenerateVariants');
  if (variantsButton) variantsButton.addEventListener('click', requestLightboxVariants);
  var adjustButton = $('lbAdjust');
  if (adjustButton) adjustButton.addEventListener('click', requestLightboxAdjust);
  if ($('lbApprove')) $('lbApprove').addEventListener('click', function () { performProjectMediaAction('approved'); });
  if ($('lbReject')) $('lbReject').addEventListener('click', function () { performProjectMediaAction('rejected'); });
  if ($('lbDelete')) $('lbDelete').addEventListener('click', function () {
    if (window.confirm('将当前作品移入回收站？原文件不会被永久删除。')) performProjectMediaAction('soft_delete');
  });
  if ($('lbRestore')) $('lbRestore').addEventListener('click', function () { performProjectMediaAction('restore'); });
  if ($('lbRecycle')) $('lbRecycle').addEventListener('click', function () {
    if (window.confirm('将当前作品移入回收站？原文件不会被永久删除。')) performProjectMediaAction('soft_delete');
  });
  if ($('lbStatusRetry')) $('lbStatusRetry').addEventListener('click', function () {
    if (lbLastEngineAction) {
      runLightboxEngineAction(lbLastEngineAction.command, lbLastEngineAction.extra,
        lbLastEngineAction.button, lbLastEngineAction.successMessage);
    } else lbShow();
  });
  if ($('lbFav')) $('lbFav').addEventListener('click', function () {
    var cur = lb.imgs[lb.idx] || {};
    var key = cur.mediaId || cur.galleryAssetId || '';
    if (!key) return;
    var next = !cur.favorite;
    cur.favorite = next;
    if (cur.galleryAssetId) {
      galleryOp('gallery.favorite', { asset_id: cur.galleryAssetId, favorite: next })
        .catch(function () { cur.favorite = !next; setLightboxActionStatus('这次没处理完，列表里的内容都还在'); });
    }
    lbShow();
    setLightboxActionStatus(next ? '已收藏' : '已取消收藏');
  });
  if ($('lbSelected')) $('lbSelected').addEventListener('click', function () {
    var cur = lb.imgs[lb.idx] || {};
    var key = cur.mediaId || cur.galleryAssetId || '';
    if (!key) return;
    if (worksSelection[key]) delete worksSelection[key];
    else worksSelection[key] = { projectId: cur.projectId, batchId: cur.batchId, mediaId: cur.mediaId, galleryAssetId: cur.galleryAssetId };
    lbShow();
    setLightboxActionStatus('已选定 ' + Object.keys(worksSelection).length + ' 件');
  });
  $('lbClose').addEventListener('click', closeLightbox);
  if ($('lbPrev')) $('lbPrev').addEventListener('click', function () { lbStep(-1); });
  if ($('lbNext')) $('lbNext').addEventListener('click', function () { lbStep(1); });
  $('lightbox').addEventListener('click', function (e) { if (e.target === $('lightbox')) closeLightbox(); });
  $('lightbox').addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      closeLightbox();
      return;
    }
    if (e.key === 'ArrowLeft') { e.preventDefault(); lbStep(-1); return; }
    if (e.key === 'ArrowRight') { e.preventDefault(); lbStep(1); return; }
    if (e.key !== 'Tab') return;
    var focusable = Array.prototype.slice.call(
      $('lightbox').querySelectorAll('button:not([disabled])'));
    if (!focusable.length) return;
    var first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault(); first.focus();
    }
  });
}


/* ---------- 导演生产：九阶段、镜头执行、连戏与拼接 ---------- */
function productionCall(cmd, args) {
  return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
    if (!result || result.ok !== true) throw new Error(result && result.error || '操作未完成');
    return result.data || {};
  });
}
function renderProductionView() {
  state.currentView = 'production';
  $('workspace').classList.add('is-production-view');
  $('workspace').classList.remove('is-platform-home', 'is-project-home', 'is-project-detail');
  $('listPane').innerHTML = '<div class="state-note">正在读取项目…</div>';
  $('detailPane').innerHTML = '<div class="detail-empty">选择项目后可查看九阶段、镜头表、连戏检查和视频拼接。</div>';
  API.get('/api/projects').then(function (data) {
    if (state.currentView !== 'production') return;
    state.cache.productionProjects = data || { items: [] };
    var projects = itemsOf('productionProjects');
    if (!projects.length) {
      $('listPane').innerHTML = '<div class="state">还没有项目。请先到「项目」页创建项目。</div>'
        + '<button type="button" class="tool-btn" id="productionGoProjects">前往项目页</button>';
      var go = $('productionGoProjects');
      if (go) go.addEventListener('click', function () { loadView('projects', { clearQuery: true }); });
      return;
    }
    var html = '<div class="production-list-head"><h2>项目生产</h2><p>选择一个项目，打开其导演生产档案。</p></div>';
    for (var i = 0; i < projects.length; i++) {
      var item = projects[i] || {};
      html += '<button type="button" class="card production-project-card" data-production-project="' + esc(item.id) + '">'
        + '<span class="card-title">' + esc(item.name || item.id) + '</span>'
        + '<span class="card-meta">' + esc(item.id) + '</span></button>';
    }
    $('listPane').innerHTML = html;
    var cards = $('listPane').querySelectorAll('[data-production-project]');
    for (var j = 0; j < cards.length; j++) {
      cards[j].addEventListener('click', function () {
        var id = this.getAttribute('data-production-project');
        var project = projects.find(function (entry) { return String(entry.id) === String(id); });
        if (project) openProductionProject(project);
      });
    }
  }).catch(function (err) {
    if (state.currentView !== 'production') return;
    $('listPane').innerHTML = '<div class="state state-error">项目读取失败：' + esc(errMsg(err)) + '</div>'
      + '<button type="button" class="retry-btn" id="productionRetry">重试</button>';
    var retry = $('productionRetry');
    if (retry) retry.addEventListener('click', renderProductionView);
  });
}
function renderProductionSetup(project, error) {
  $('detailPane').innerHTML = '<div class="detail-head"><div><h2>' + esc(project.name || project.id) + '</h2>'
    + '<div class="detail-sub">导演生产档案</div></div></div>'
    + '<p class="state-note">该项目尚未建立导演生产档案，或当前读取失败。初始化会使用相同项目 ID，不会新建第二个项目。</p>'
    + (error ? '<p class="production-error">' + esc(error) + '</p>' : '')
    + '<button type="button" class="tool-btn" id="productionInitialize">初始化九阶段生产档案</button>'
    + '<p id="productionStatus" class="production-status" aria-live="polite"></p>';
  var button = $('productionInitialize');
  if (button) button.addEventListener('click', function () {
    button.disabled = true;
    productionCall('production.project.create', { project_id: project.id, name: project.name || project.id })
      .then(function () { openProductionProject(project); })
      .catch(function (err) {
        var status = $('productionStatus');
        if (status) status.textContent = '初始化失败：' + errMsg(err);
        button.disabled = false;
      });
  });
}
function openProductionProject(project) {
  state.productionProject = project;
  state.productionRecord = null;
  state.productionShots = [];
  var previousEpisode = state.productionEpisode;
  $('detailPane').innerHTML = '<div class="state-note">正在读取导演生产档案…</div>';
  productionCall('production.project.get', { project_id: project.id }).then(function (data) {
    if (state.currentView !== 'production' || !state.productionProject
        || state.productionProject.id !== project.id) return;
    state.productionRecord = data.project || null;
    if (!state.productionRecord) throw new Error('生产档案返回为空');
    return productionCall('production.workflow.get', { project_id: project.id }).then(function (workflowData) {
      state.productionRecord.workflow = workflowData.workflow || state.productionRecord.workflow;
      var episodes = Object.keys(state.productionRecord.episodes || {});
      state.productionEpisode = episodes.indexOf(previousEpisode) >= 0 ? previousEpisode : (episodes[0] || '');
      if (state.productionEpisode) {
        return productionCall('production.shots.list', {
          project_id: project.id, episode_id: state.productionEpisode
        }).then(function (episode) {
          state.productionShots = episode.shots || [];
          renderProductionWorkspace();
        });
      }
      renderProductionWorkspace();
    });
  }).catch(function (err) {
    if (state.currentView === 'production') renderProductionSetup(project, errMsg(err));
  });
}
function productionSampleArtifact(stageId) {
  var samples = {
    '01': { genre: '类型', audience: '目标观众', tone: '整体基调', references: ['参考方向'], constraints: ['制作约束'] },
    '02': { characters: [{ name: '角色名', appearance: '外观设定', acting_profile: '表演特征' }] },
    '03': { locations: ['场景名'], rules: ['世界规则'] },
    '04': { scenes: [{ dramatic_task: '本场戏的戏剧任务', duration_seconds: 30 }] },
    '05': { script: '在这里填写剧本内容', duration_seconds: 30, target_duration_seconds: 30 },
    '06': { report: '在这里填写压力测试报告' },
    '07': { character_cards: ['角色资产 ID'], scene_grids: ['场景资产 ID'] },
    '08': { performance_cards: ['表演卡 ID'], voice_locks: ['声音锁定说明'] },
    '09': { episode_id: state.productionEpisode || 'episode-001' }
  };
  return samples[stageId] || {};
}
function renderProductionWorkspace() {
  var project = state.productionRecord;
  if (!project) return;
  var workflow = project.workflow || {};
  var stages = workflow.stages || [];
  var currentId = String(workflow.current || '');
  var current = stages.find(function (stage) { return String(stage.id) === currentId; });
  var html = '<div class="detail-head"><div><h2>' + esc(project.name || project.id) + '</h2>'
    + '<div class="detail-sub">九阶段导演流程 · 项目 ID ' + esc(project.id) + '</div></div>'
    + '<button type="button" class="tool-btn" id="productionRefresh">刷新</button></div>';
  var gpu = state.gpuRuntime || (state.gpuRuntime = { status: '尚未检查', matrix: null, selected: null, lastAsset: null });
  html += '<section class="production-section gpu-control-section"><div class="production-section-head"><h3>云 GPU 生产控制台</h3>'
    + '<span>平台授权、开卡、部署、生成与资源释放</span></div>'
    + '<div class="production-actions"><button type="button" class="tool-btn" id="gpuCheckAuth">检查 AMD 登录与积分</button>'
    + '<button type="button" class="tool-btn" id="gpuOpenCard">申请 GPU 资源</button>'
    + '<button type="button" class="tool-btn" id="gpuDeploy">部署 / 检查 ComfyUI</button>'
    + '<button type="button" class="tool-btn" id="gpuStopCard">释放 GPU 资源</button></div>'
    + '<p id="gpuRuntimeStatus" class="production-status" aria-live="polite">' + esc(gpu.status || '尚未检查') + '</p>'
    + '<div class="production-episode-row"><label for="gpuMatrixId">GPU 型号</label><input id="gpuMatrixId" maxlength="128" placeholder="输入平台实际 GPU 型号 ID">'
    + '<label for="gpuPrecisionTier">精细度档位</label><input id="gpuPrecisionTier" maxlength="64" placeholder="输入矩阵支持的档位">'
    + '<button type="button" class="tool-btn" id="gpuMatrixQuery">查询最优生产方案</button></div>'
    + '<p id="gpuMatrixStatus" class="production-status">' + esc(gpu.selected ? ('已选择：' + gpu.selected.gpu_id + ' · ' + gpu.selected.precision_tier) : '尚未选择已验证的 GPU 与精细度方案') + '</p>'
    + '<label class="production-label" for="gpuPrompt">创作提示词</label><textarea id="gpuPrompt" class="production-json" rows="3" maxlength="8000" placeholder="用自然语言描述想生成的画面"></textarea>'
    + '<button type="button" class="tool-btn" id="gpuGenerateImage">生成图片</button>'
    + '<p id="gpuGenerateStatus" class="production-status">' + esc(gpu.lastAsset ? ('最近产物：' + gpu.lastAsset.name) : '生成结果会进入作品库，仍需人工审核。') + '</p></section>';
  html += '<section class="production-section"><div class="production-section-head"><h3>阶段进度</h3>'
    + '<span>' + esc(current ? current.name : (workflow.completed ? '已完成' : '未开始')) + '</span></div>'
    + '<div class="production-stage-grid">';
  for (var i = 0; i < stages.length; i++) {
    var stage = stages[i], status = stage.status || 'pending';
    html += '<div class="production-stage ' + (String(stage.id) === currentId ? 'is-current' : '') + '">'
      + '<span class="production-stage-number">' + esc(stage.id) + '</span>'
      + '<strong>' + esc(stage.name) + '</strong><span class="production-stage-status">' + esc(status) + '</span>'
      + (stage.gate && stage.gate.status ? '<small>闸门 ' + esc(stage.gate.status) + '</small>' : '') + '</div>';
  }
  html += '</div></section>';
  if (current) {
    var artifact = current.artifact || productionSampleArtifact(current.id);
    var evidence = current.evidence || (String(current.id) === '07' ? { human_verified: false } : {});
    html += '<section class="production-section"><div class="production-section-head"><h3>当前阶段：' + esc(current.id) + ' · ' + esc(current.name) + '</h3>'
      + '<span>版本 ' + esc((current.versions || []).length) + '</span></div>'
      + '<label class="production-label" for="productionArtifact">阶段产物（JSON）</label>'
      + '<textarea id="productionArtifact" class="production-json" rows="7" spellcheck="false">' + esc(JSON.stringify(artifact, null, 2)) + '</textarea>'
      + '<label class="production-label" for="productionEvidence">验证补充（JSON）</label>'
      + '<textarea id="productionEvidence" class="production-json" rows="3" spellcheck="false">' + esc(JSON.stringify(evidence, null, 2)) + '</textarea>'
      + '<div class="production-actions"><button type="button" class="tool-btn" id="productionSubmitStage">提交并检查</button>'
      + '<button type="button" class="tool-btn" id="productionAdvanceStage" ' + (current.gate && current.gate.status === 'PASS' ? '' : 'disabled') + '>通过闸门并推进</button>'
      + (current.optional ? '<button type="button" class="tool-btn" id="productionSkipStage">跳过可选阶段</button>' : '') + '</div>'
      + '<p id="productionStatus" class="production-status" aria-live="polite"></p>'
      + (current.gate ? '<div class="production-gate">闸门：' + esc(current.gate.status) + ' · ' + esc((current.gate.missing || []).join('、')) + '</div>' : '')
      + '</section>';
  } else {
    html += '<section class="production-section"><p class="state-note">九阶段流程已完成。</p></section>';
  }
  var episodes = project.episodes || {}, episodeIds = Object.keys(episodes);
  html += '<section class="production-section"><div class="production-section-head"><h3>镜头表</h3>'
    + '<span>' + state.productionShots.length + ' 个镜头</span></div>'
    + '<div class="production-episode-row"><label for="productionEpisode">集数 ID</label><select id="productionEpisode"><option value="">选择集数</option>';
  for (var e = 0; e < episodeIds.length; e++) {
    html += '<option value="' + esc(episodeIds[e]) + '" ' + (episodeIds[e] === state.productionEpisode ? 'selected' : '') + '>' + esc(episodeIds[e]) + '</option>';
  }
  html += '</select><input id="productionNewEpisode" maxlength="128" placeholder="新集数 ID">'
    + '<button type="button" class="tool-btn" id="productionLoadEpisode">读取</button></div>'
    + '<label class="production-label" for="productionShotsInput">批量新增镜头（JSON 数组）</label>'
    + '<textarea id="productionShotsInput" class="production-json" rows="5" spellcheck="false">'
    + esc(JSON.stringify([{ sequence: 1, prompt: '镜头描述', negative_prompt: '', duration_seconds: 3 }], null, 2))
    + '</textarea><button type="button" class="tool-btn" id="productionAddShots">创建镜头</button><div class="production-shot-list">';
  if (!state.productionEpisode) html += '<p class="state-note">先输入新集数 ID 或选择已有集数。</p>';
  for (var s = 0; s < state.productionShots.length; s++) {
    var shot = state.productionShots[s], candidate = (shot.candidates || [])[0] || {};
    html += '<article class="production-shot"><div class="production-shot-head"><strong>'
      + esc(shot.sequence + ' · ' + shot.shot_id) + '</strong><span>' + esc(shot.status) + '</span></div>'
      + '<p>' + esc(shot.prompt) + '</p><small>时长 ' + esc(shot.duration_seconds) + ' 秒 · 视频 ' + esc(shot.video_status) + '</small>'
      + (shot.last_error || shot.video_error ? '<p class="production-error">' + esc(shot.last_error || shot.video_error) + '</p>' : '')
      + '<div class="production-actions">';
    if (shot.status === 'pending' || shot.status === 'retrying') html += '<button type="button" class="tool-btn" data-shot-action="execute" data-shot-id="' + esc(shot.shot_id) + '">生成图片</button>';
    if (shot.status === 'review' && (shot.candidates || []).length) {
      var candidates = shot.candidates || [];
      for (var candidateIndex = 0; candidateIndex < candidates.length; candidateIndex++) {
        var candidateItem = candidates[candidateIndex];
        html += '<button type="button" class="tool-btn" data-shot-action="approve" data-shot-id="' + esc(shot.shot_id)
          + '" data-candidate-id="' + esc(candidateItem.asset_id) + '">采用候选 ' + (candidateIndex + 1) + '</button>';
      }
      html += '<button type="button" class="tool-btn" data-shot-action="reject" data-shot-id="' + esc(shot.shot_id) + '">驳回返工</button>';
    }
    if (shot.status === 'pending' || shot.status === 'rejected' || shot.status === 'failed') {
      html += '<button type="button" class="tool-btn" data-shot-action="edit" data-shot-id="' + esc(shot.shot_id) + '">编辑提示词</button>';
    }
    if (shot.status === 'approved' || shot.status === 'asset') {
      if (shot.video_status === 'not_started' || shot.video_status === 'failed') html += '<button type="button" class="tool-btn" data-shot-action="video" data-shot-id="' + esc(shot.shot_id) + '">生成视频</button>';
      if (shot.status === 'approved') html += '<button type="button" class="tool-btn" data-shot-action="promote" data-shot-id="' + esc(shot.shot_id) + '">纳入资产</button>';
    }
    if (shot.status === 'rejected' || shot.status === 'failed') html += '<button type="button" class="tool-btn" data-shot-action="retry" data-shot-id="' + esc(shot.shot_id) + '">重新排队</button>';
    html += '</div></article>';
  }
  html += '</div><div class="production-actions"><button type="button" class="tool-btn" id="productionContinuity">连戏检查</button>'
    + '<button type="button" class="tool-btn" id="productionStitchPlan">拼接预览</button><button type="button" class="tool-btn" id="productionStitchExecute">执行拼接</button></div>'
    + '<pre class="production-report" id="productionReport">' + esc(state.productionReport ? JSON.stringify(state.productionReport, null, 2) : '检查结果将在这里显示。') + '</pre></section>';
  $('detailPane').innerHTML = html;
  bindProductionWorkspace();
}
function productionRefreshProject(message) {
  var status = $('productionStatus');
  if (status) status.textContent = message || '操作成功，正在回读…';
  if (state.productionProject) openProductionProject(state.productionProject);
}
function bindProductionWorkspace() {
  var gpu = state.gpuRuntime || (state.gpuRuntime = { status: '尚未检查', matrix: null, selected: null, lastAsset: null });
  function gpuStatus(message) {
    gpu.status = message;
    var node = $('gpuRuntimeStatus');
    if (node) node.textContent = message;
  }
  var authButton = $('gpuCheckAuth');
  if (authButton) authButton.addEventListener('click', function () {
    authButton.disabled = true; gpuStatus('正在读取 AMD 授权与积分…');
    productionCall('collect_points', { platform: 'amd' }).then(function (result) {
      gpuStatus('AMD API 读取成功；积分：' + (result.points == null ? '未知' : result.points)
        + '；资料完成：' + (result.userinfo && result.userinfo.IsProfileComplete === true ? '是' :
          result.userinfo && result.userinfo.IsProfileComplete === false ? '否' : '未知'));
    }).catch(function (err) { gpuStatus('AMD 授权检查未通过：' + errMsg(err)); })
      .finally(function () { authButton.disabled = false; });
  });
  var openButton = $('gpuOpenCard');
  if (openButton) openButton.addEventListener('click', function () {
    if (!window.confirm('申请云 GPU 可能产生平台费用。请确认已在平台完成充值并接受相关费用。继续申请？')) return;
    openButton.disabled = true; gpuStatus('正在向 AMD 平台申请 GPU…');
    productionCall('open_card', { platform: 'amd', idem: 'ui-open-' + Date.now() }).then(function (result) {
      gpuStatus('平台返回：' + (result.status || 'UNKNOWN') + (result.endpoint && result.endpoint.host ? ' · ' + result.endpoint.host : '')
        + (result.need_poll ? ' · 等待资源分配，请稍后重试检查' : ''));
    }).catch(function (err) { gpuStatus('开卡未完成：' + errMsg(err)); })
      .finally(function () { openButton.disabled = false; });
  });
  var deployButton = $('gpuDeploy');
  if (deployButton) deployButton.addEventListener('click', function () {
    if (!window.confirm('将通过已分配的 GPU 实例执行 ComfyUI 部署。继续？')) return;
    deployButton.disabled = true; gpuStatus('正在部署 ComfyUI 并等待 /system_stats 验证…');
    productionCall('deploy', {}).then(function (result) {
      gpuStatus('部署状态：' + (result.status || 'UNKNOWN') + ' · SSH rc='
        + (result.data && result.data.ssh_rc != null ? result.data.ssh_rc : '未知')
        + ' · ComfyUI=' + (result.data && result.data.system_stats_ok ? '已验证' : '未验证'));
    }).catch(function (err) { gpuStatus('部署未完成：' + errMsg(err)); })
      .finally(function () { deployButton.disabled = false; });
  });
  var stopButton = $('gpuStopCard');
  if (stopButton) stopButton.addEventListener('click', function () {
    if (!window.confirm('释放 GPU 会终止当前实例资源。确认停止并释放？')) return;
    stopButton.disabled = true; gpuStatus('正在请求平台释放 GPU…');
    productionCall('stop_card', { platform: 'amd' }).then(function (result) {
      gpuStatus('平台资源状态：' + (result.status || (result.released ? 'RELEASED' : 'UNKNOWN')));
    }).catch(function (err) { gpuStatus('释放请求未完成：' + errMsg(err)); })
      .finally(function () { stopButton.disabled = false; });
  });
  var matrixButton = $('gpuMatrixQuery');
  if (matrixButton) matrixButton.addEventListener('click', function () {
    var gpuId = $('gpuMatrixId').value.trim(), tier = $('gpuPrecisionTier').value.trim();
    if (!gpuId || !tier) { $('gpuMatrixStatus').textContent = '请填写 GPU 型号 ID 和精细度档位。'; return; }
    matrixButton.disabled = true; $('gpuMatrixStatus').textContent = '正在查询已发布的最优矩阵…';
    productionCall('model.matrix_query', { gpu_id: gpuId, precision_tier: tier }).then(function (result) {
      if (!result.data || !result.data.length) throw new Error('该 GPU 与精细度组合没有可用矩阵');
      return productionCall('model.select', { gpu_id: gpuId, precision_tier: tier });
    }).then(function (selected) {
      gpu.selected = selected; gpu.matrix = { gpu_id: gpuId, precision_tier: tier };
      $('gpuMatrixStatus').textContent = '已选择已验证方案：' + gpuId + ' · ' + tier
        + ' · ' + (selected.template && selected.template.model || '模型已绑定');
    }).catch(function (err) { gpu.selected = null; $('gpuMatrixStatus').textContent = '矩阵不可用：' + errMsg(err); })
      .finally(function () { matrixButton.disabled = false; });
  });
  var generateButton = $('gpuGenerateImage');
  if (generateButton) generateButton.addEventListener('click', function () {
    var prompt = $('gpuPrompt').value.trim();
    if (!prompt) { $('gpuGenerateStatus').textContent = '请先描述要生成的画面。'; return; }
    if (!gpu.selected) { $('gpuGenerateStatus').textContent = '请先查询并选择已验证的 GPU 与精细度方案。'; return; }
    generateButton.disabled = true; $('gpuGenerateStatus').textContent = '正在提交 ComfyUI 生产任务…';
    productionCall('generate_image', { prompt: prompt, idem: 'ui-render-' + Date.now() }).then(function (result) {
      var item = result.item || {};
      gpu.lastAsset = item;
      return productionCall('gallery.materialize', { studio_asset_id: item.id, folder: 'production' })
        .then(function (archived) {
          $('gpuGenerateStatus').textContent = '已生成并归档：' + (archived.item && archived.item.name || item.name || item.id)
            + '。当前仍为待人工审核状态。';
        });
    }).catch(function (err) { $('gpuGenerateStatus').textContent = '生产失败：' + errMsg(err); })
      .finally(function () { generateButton.disabled = false; });
  });
  var refresh = $('productionRefresh');
  if (refresh) refresh.addEventListener('click', function () { openProductionProject(state.productionProject); });
  var submit = $('productionSubmitStage');
  if (submit) submit.addEventListener('click', function () {
    var artifact, evidence;
    try { artifact = JSON.parse($('productionArtifact').value); evidence = JSON.parse($('productionEvidence').value || '{}'); }
    catch (err) { $('productionStatus').textContent = 'JSON 格式错误：' + errMsg(err); return; }
    submit.disabled = true;
    productionCall('production.workflow.submit', {
      project_id: state.productionProject.id, stage_id: state.productionRecord.workflow.current,
      artifact: artifact, evidence: evidence
    }).then(function (result) { state.productionReport = result.gate || result; productionRefreshProject('提交完成，正在回读闸门结果…'); })
      .catch(function (err) { $('productionStatus').textContent = '提交失败：' + errMsg(err); submit.disabled = false; });
  });
  var advance = $('productionAdvanceStage');
  if (advance) advance.addEventListener('click', function () {
    advance.disabled = true;
    productionCall('production.workflow.advance', { project_id: state.productionProject.id })
      .then(function (result) { state.productionReport = result; productionRefreshProject('阶段已推进，正在回读…'); })
      .catch(function (err) { $('productionStatus').textContent = '推进失败：' + errMsg(err); advance.disabled = false; });
  });
  var skip = $('productionSkipStage');
  if (skip) skip.addEventListener('click', function () {
    var stage = state.productionRecord.workflow.current, reason = window.prompt('请填写跳过原因（会写入审计）：');
    if (!reason || !reason.trim()) return;
    productionCall('production.workflow.skip', { project_id: state.productionProject.id, stage_id: stage, reason: reason.trim() })
      .then(function (result) { state.productionReport = result; productionRefreshProject('阶段已跳过，正在回读…'); })
      .catch(function (err) { $('productionStatus').textContent = '跳过失败：' + errMsg(err); });
  });
  var loadEpisode = $('productionLoadEpisode');
  if (loadEpisode) loadEpisode.addEventListener('click', function () {
    var id = $('productionNewEpisode').value.trim() || $('productionEpisode').value;
    if (!id) { $('productionStatus').textContent = '请先选择或填写集数 ID。'; return; }
    state.productionEpisode = id;
    productionCall('production.shots.list', { project_id: state.productionProject.id, episode_id: id })
      .then(function (episode) {
        state.productionShots = episode.shots || [];
        state.productionRecord.episodes[id] = state.productionRecord.episodes[id] || { id: id, shots: state.productionShots };
        renderProductionWorkspace();
      }).catch(function (err) { $('productionStatus').textContent = '读取镜头失败：' + errMsg(err); });
  });
  var addShots = $('productionAddShots');
  if (addShots) addShots.addEventListener('click', function () {
    var episode = $('productionNewEpisode').value.trim() || $('productionEpisode').value || state.productionEpisode, shots;
    try { shots = JSON.parse($('productionShotsInput').value); }
    catch (err) { $('productionStatus').textContent = '镜头 JSON 格式错误：' + errMsg(err); return; }
    if (!episode) { $('productionStatus').textContent = '请先填写集数 ID。'; return; }
    if (!Array.isArray(shots) || !shots.length) { $('productionStatus').textContent = '镜头必须是非空 JSON 数组。'; return; }
    addShots.disabled = true;
    productionCall('production.shots.add', { project_id: state.productionProject.id, episode_id: episode, shots: shots })
      .then(function () { state.productionEpisode = episode; productionRefreshProject('镜头已创建，正在回读…'); })
      .catch(function (err) { $('productionStatus').textContent = '创建镜头失败：' + errMsg(err); addShots.disabled = false; });
  });
  var shotButtons = $('detailPane').querySelectorAll('[data-shot-action]');
  for (var i = 0; i < shotButtons.length; i++) shotButtons[i].addEventListener('click', function () {
    var button = this, action = button.getAttribute('data-shot-action');
    var args = { project_id: state.productionProject.id, episode_id: state.productionEpisode, shot_id: button.getAttribute('data-shot-id') };
    if (action === 'execute' || action === 'video') args.options = {};
    if (action === 'approve') { args.decision = 'approved'; args.candidate_id = button.getAttribute('data-candidate-id'); }
    if (action === 'reject') args.decision = 'rejected';
    if (action === 'edit') {
      var currentShot = state.productionShots.find(function (item) { return item.shot_id === args.shot_id; });
      var promptText = window.prompt('编辑镜头提示词', currentShot ? currentShot.prompt : '');
      if (promptText === null) return;
      productionCall('production.shot.update', {
        project_id: args.project_id, episode_id: args.episode_id, shot_id: args.shot_id,
        updates: { prompt: promptText }
      }).then(function () { productionRefreshProject('镜头已更新，正在回读…'); })
        .catch(function (err) { var status = $('productionStatus'); if (status) status.textContent = '更新失败：' + errMsg(err); });
      return;
    }
    var commands = { execute: 'production.shot.execute', video: 'production.shot.video', approve: 'production.shot.review',
      reject: 'production.shot.review', retry: 'production.shot.retry', promote: 'production.shot.promote' };
    button.disabled = true;
    productionCall(commands[action], args).then(function (result) {
      state.productionReport = result; productionRefreshProject('镜头操作完成，正在回读…');
    }).catch(function (err) { var status = $('productionStatus'); if (status) status.textContent = '镜头操作失败：' + errMsg(err); button.disabled = false; });
  });
  var continuity = $('productionContinuity');
  if (continuity) continuity.addEventListener('click', function () {
    productionCall('production.continuity.check', { project_id: state.productionProject.id, episode_id: state.productionEpisode })
      .then(function (result) { state.productionReport = result; renderProductionWorkspace(); })
      .catch(function (err) { $('productionReport').textContent = '检查失败：' + errMsg(err); });
  });
  var plan = $('productionStitchPlan');
  if (plan) plan.addEventListener('click', function () {
    productionCall('production.stitch.plan', { project_id: state.productionProject.id, episode_id: state.productionEpisode })
      .then(function (result) { state.productionReport = result; renderProductionWorkspace(); })
      .catch(function (err) { $('productionReport').textContent = '拼接预览失败：' + errMsg(err); });
  });
  var stitch = $('productionStitchExecute');
  if (stitch) stitch.addEventListener('click', function () {
    if (!window.confirm('将使用已审核通过的视频片段执行拼接，是否继续？')) return;
    stitch.disabled = true;
    productionCall('production.stitch.execute', { project_id: state.productionProject.id, episode_id: state.productionEpisode, fps: 24 })
      .then(function (result) { state.productionReport = result; productionRefreshProject('拼接已完成，正在回读产物…'); })
      .catch(function (err) { $('productionReport').textContent = '拼接失败：' + errMsg(err); stitch.disabled = false; });
  });
}


/* ---------- 完整复现：图捕获、重放、变体、参数槽与 sidecar ---------- */
function reproductionCall(cmd, args) {
  return API.post('/api/op', { cmd: cmd, args: args || {} }).then(function (result) {
    if (!result || result.ok !== true) throw new Error(result && result.error || '复现操作未完成');
    return result.data || {};
  });
}
function renderReproductionView() {
  state.currentView = 'reproduction';
  $('workspace').classList.add('is-reproduction-view');
  $('workspace').classList.remove('is-platform-home', 'is-project-home', 'is-project-detail', 'is-production-view');
  renderReproductionWorkspace();
}
function renderReproductionWorkspace() {
  if (state.currentView !== 'reproduction') return;
  var graph = state.reproGraph || '';
  var sidecar = state.reproSidecar || '';
  $('listPane').innerHTML =
    '<div class="repro-head"><div class="eyebrow">COMFYUI · COMPLETE REPRODUCTION</div><h2>工作流复现</h2>'
    + '<p>粘贴 ComfyUI 历史记录或完整节点图；所有变更先在工作台生成、校验，不会自动提交到云端执行。</p></div>'
    + '<section class="repro-section"><h3>1. 从历史记录捕获</h3>'
    + '<textarea id="reproHistoryInput" rows="5" placeholder="粘贴 ComfyUI history entry JSON（包含 prompt[2] 完整节点图）">' + esc(state.reproHistory) + '</textarea>'
    + '<input id="reproCapturePrefix" type="text" placeholder="可选：校验 SaveImage 文件名前缀" value="' + esc(state.reproCapturePrefix || '') + '">'
    + '<button type="button" class="tool-btn" id="reproCapture">捕获完整节点图</button></section>'
    + '<section class="repro-section"><h3>2. 节点图</h3>'
    + '<textarea id="reproGraphInput" rows="10" spellcheck="false" placeholder="粘贴完整 workflow/API prompt JSON 节点图">' + esc(graph) + '</textarea>'
    + '<button type="button" class="tool-btn" id="reproUseGraph">载入并检查节点图</button></section>'
    + '<section class="repro-section"><h3>3. 重放与变体</h3>'
    + '<label>随机种子<input id="reproSeed" type="number" min="0" step="1" placeholder="留空则保持原种子" value="' + esc(state.reproSeed) + '"></label>'
    + '<label>文件名前缀<input id="reproPrefix" type="text" maxlength="128" placeholder="可选，例如 runs/variant" value="' + esc(state.reproPrefix) + '"></label>'
    + '<button type="button" class="tool-btn" id="reproReplay">生成重放图并验证</button>'
    + '<label>变体种子（逗号分隔，最多 32 个）<input id="reproSeeds" type="text" placeholder="例如 101,102,103" value="' + esc(state.reproSeeds) + '"></label>'
    + '<button type="button" class="tool-btn" id="reproVariants">生成多组变体</button></section>'
    + '<section class="repro-section"><h3>4. 可编辑参数槽</h3>'
    + '<div class="repro-actions"><button type="button" class="tool-btn" id="reproSlotsHelp">查看支持的参数</button>'
    + '<button type="button" class="tool-btn" id="reproSlotsExtract">提取参数槽</button></div>'
    + '<textarea id="reproSlotsInput" rows="6" spellcheck="false">' + esc(state.reproSlots || '{}') + '</textarea>'
    + '<button type="button" class="tool-btn" id="reproSlotsApply">应用参数并生成新图</button></section>'
    + '<section class="repro-section"><h3>5. 复现记录（sidecar）</h3>'
    + '<label>素材 ID<input id="reproMediaId" type="text" maxlength="128" placeholder="保存/读取时必填" value="' + esc(state.reproMediaId) + '"></label>'
    + '<label>素材相对路径<input id="reproRel" type="text" placeholder="可选" value="' + esc(state.reproRel) + '"></label>'
    + '<label>素材名称<input id="reproName" type="text" placeholder="可选" value="' + esc(state.reproName) + '"></label>'
    + '<label>运行 ID<input id="reproRunId" type="text" placeholder="可选" value="' + esc(state.reproRunId) + '"></label>'
    + '<button type="button" class="tool-btn" id="reproSidecarBuild">生成复现记录</button>'
    + '<textarea id="reproSidecarInput" rows="6" spellcheck="false" placeholder="sidecar JSON">' + esc(sidecar) + '</textarea>'
    + '<div class="repro-actions"><button type="button" class="tool-btn" id="reproSidecarValidate">校验记录</button>'
    + '<button type="button" class="tool-btn" id="reproSidecarSave">保存版本</button>'
    + '<button type="button" class="tool-btn" id="reproSidecarLoad">读取最新版本</button></div>'
    + '<label>指定 SHA-256 版本（可选）<input id="reproGraphFp" type="text" maxlength="64" placeholder="留空读取最新版本"></label></section>'
    + '<div id="reproStatus" class="repro-status" aria-live="polite"></div>';
  $('detailPane').innerHTML = state.reproResult
    ? '<div class="detail-head"><div><h2>复现结果</h2><div class="detail-sub">服务端回读结果</div></div></div><pre class="repro-output">' + esc(JSON.stringify(state.reproResult, null, 2)) + '</pre>'
    : '<div class="detail-empty">操作结果、完整性校验和复现记录会显示在这里。</div>';
  function el(id) { return $(id); }
  function readGraph() {
    var raw = el('reproGraphInput').value.trim();
    if (!raw) throw new Error('请先粘贴或捕获完整节点图。');
    var value = JSON.parse(raw);
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('节点图必须是 JSON 对象。');
    state.reproGraph = raw;
    return value;
  }
  function readSidecar() {
    var raw = el('reproSidecarInput').value.trim();
    if (!raw) throw new Error('请先生成或粘贴 sidecar JSON。');
    var value = JSON.parse(raw);
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('sidecar 必须是 JSON 对象。');
    state.reproSidecar = raw;
    return value;
  }
  function show(title, data) {
    state.reproResult = { title: title, result: data };
    el('detailPane').innerHTML = '<div class="detail-head"><div><h2>' + esc(title) + '</h2><div class="detail-sub">服务端回读结果</div></div></div>'
      + '<pre class="repro-output">' + esc(JSON.stringify(data, null, 2)) + '</pre>';
    el('reproStatus').textContent = title + '：完成';
  }
  function fail(err) {
    el('reproStatus').textContent = '操作失败：' + errMsg(err);
    state.reproResult = { error: errMsg(err) };
    el('detailPane').innerHTML = '<div class="state state-error">操作失败：' + esc(errMsg(err)) + '</div>';
  }
  function run(id, cmd, args, done) {
    var button = el(id);
    if (button) button.disabled = true;
    reproductionCall(cmd, args).then(function (data) { if (done) done(data); show(cmd, data); })
      .catch(fail).finally(function () { if (button) button.disabled = false; });
  }
  el('reproHistoryInput').addEventListener('input', function () { state.reproHistory = this.value; });
  el('reproCapturePrefix').addEventListener('input', function () { state.reproCapturePrefix = this.value; });
  el('reproSeed').addEventListener('input', function () { state.reproSeed = this.value; });
  el('reproPrefix').addEventListener('input', function () { state.reproPrefix = this.value; });
  el('reproSeeds').addEventListener('input', function () { state.reproSeeds = this.value; });
  el('reproMediaId').addEventListener('input', function () { state.reproMediaId = this.value; });
  el('reproRel').addEventListener('input', function () { state.reproRel = this.value; });
  el('reproName').addEventListener('input', function () { state.reproName = this.value; });
  el('reproRunId').addEventListener('input', function () { state.reproRunId = this.value; });
  el('reproGraphFp').addEventListener('input', function () { state.reproGraphFp = this.value; });
  el('reproGraphInput').addEventListener('input', function () { state.reproGraph = this.value; });
  el('reproSlotsInput').addEventListener('input', function () { state.reproSlots = this.value; });
  el('reproSidecarInput').addEventListener('input', function () { state.reproSidecar = this.value; });
  el('reproCapture').addEventListener('click', function () {
    var history;
    try { history = JSON.parse(el('reproHistoryInput').value); } catch (err) { fail(new Error('历史记录 JSON 格式错误：' + errMsg(err))); return; }
    run('reproCapture', 'repro.capture', { history_entry: history, prefix: el('reproCapturePrefix').value.trim() || null }, function (data) {
      if (data.graph) { state.reproGraph = JSON.stringify(data.graph, null, 2); el('reproGraphInput').value = state.reproGraph; }
    });
  });
  el('reproUseGraph').addEventListener('click', function () {
    try { var value = readGraph(); reproductionCall('repro.slots.extract', { graph: value }).then(function (data) { show('节点图已载入', { node_count: Object.keys(value).length, available_slots: data.slots || {} }); }).catch(fail); }
    catch (err) { fail(err); }
  });
  el('reproReplay').addEventListener('click', function () {
    var graph, seedText = el('reproSeed').value.trim(), seed = null;
    try { graph = readGraph(); } catch (err) { fail(err); return; }
    if (seedText) { seed = Number(seedText); if (!Number.isSafeInteger(seed) || seed < 0) { fail(new Error('随机种子必须是 0 到 JS 安全整数范围内的整数。')); return; } }
    run('reproReplay', 'repro.replay', { graph: graph, seed: seed, prefix: el('reproPrefix').value.trim() || null }, function (data) {
      if (data.graph) { state.reproGraph = JSON.stringify(data.graph, null, 2); el('reproGraphInput').value = state.reproGraph; }
    });
  });
  el('reproVariants').addEventListener('click', function () {
    var graph, seeds;
    try { graph = readGraph(); seeds = el('reproSeeds').value.split(',').map(function (v) { return Number(v.trim()); }); }
    catch (err) { fail(err); return; }
    if (!seeds.length || seeds.length > 32 || seeds.some(function (v) { return !Number.isSafeInteger(v) || v < 0; })) { fail(new Error('请填写 1 到 32 个有效的非负整数种子。')); return; }
    run('reproVariants', 'repro.variants', { graph: graph, seeds: seeds, prefix: el('reproPrefix').value.trim() || null });
  });
  el('reproSlotsHelp').addEventListener('click', function () { run('reproSlotsHelp', 'repro.slots.help', {}); });
  el('reproSlotsExtract').addEventListener('click', function () {
    var graph; try { graph = readGraph(); } catch (err) { fail(err); return; }
    run('reproSlotsExtract', 'repro.slots.extract', { graph: graph }, function (data) {
      state.reproSlots = JSON.stringify(data.slots || {}, null, 2); el('reproSlotsInput').value = state.reproSlots;
    });
  });
  el('reproSlotsApply').addEventListener('click', function () {
    var graph, slots;
    try { graph = readGraph(); slots = JSON.parse(el('reproSlotsInput').value); } catch (err) { fail(new Error('节点图或参数槽 JSON 无效：' + errMsg(err))); return; }
    run('reproSlotsApply', 'repro.slots.apply', { graph: graph, slots: slots }, function (data) {
      if (data.graph) { state.reproGraph = JSON.stringify(data.graph, null, 2); el('reproGraphInput').value = state.reproGraph; }
    });
  });
  el('reproSidecarBuild').addEventListener('click', function () {
    var graph; try { graph = readGraph(); } catch (err) { fail(err); return; }
    run('reproSidecarBuild', 'repro.sidecar.build', { graph: graph, rel: el('reproRel').value, name: el('reproName').value, source: 'comfyui', run_id: el('reproRunId').value }, function (data) {
      if (data.sidecar) { state.reproSidecar = JSON.stringify(data.sidecar, null, 2); el('reproSidecarInput').value = state.reproSidecar; }
    });
  });
  el('reproSidecarValidate').addEventListener('click', function () {
    var sidecar; try { sidecar = readSidecar(); } catch (err) { fail(err); return; }
    run('reproSidecarValidate', 'repro.sidecar.validate', { sidecar: sidecar });
  });
  el('reproSidecarSave').addEventListener('click', function () {
    var sidecar, mediaId = el('reproMediaId').value.trim();
    try { sidecar = readSidecar(); } catch (err) { fail(err); return; }
    if (!mediaId) { fail(new Error('保存复现记录必须填写素材 ID。')); return; }
    run('reproSidecarSave', 'repro.sidecar.save', { media_id: mediaId, sidecar: sidecar });
  });
  el('reproSidecarLoad').addEventListener('click', function () {
    var mediaId = el('reproMediaId').value.trim();
    if (!mediaId) { fail(new Error('读取复现记录必须填写素材 ID。')); return; }
    run('reproSidecarLoad', 'repro.sidecar.load', { media_id: mediaId, graph_fp: el('reproGraphFp').value.trim() || null }, function (data) {
      if (data.sidecar) { state.reproSidecar = JSON.stringify(data.sidecar, null, 2); el('reproSidecarInput').value = state.reproSidecar; }
    });
  });
}

/* ---------- 用户偏好：双语 + 明暗主题 + 水印（S-01） ---------- */
var WATERMARK_KEY = 'forge.watermark.v1';
var watermarkState = { enabled: true, opacity: 0.07 };
function readWatermarkPreference() {
  try {
    var raw = window.localStorage && window.localStorage.getItem(WATERMARK_KEY);
    var parsed = raw ? JSON.parse(raw) : null;
    if (parsed && typeof parsed === 'object') {
      watermarkState.enabled = parsed.enabled !== false;
      var op = Number(parsed.opacity);
      watermarkState.opacity = isFinite(op) ? clamp(op, 0, 0.20) : 0.07;
    }
  } catch (_) {}
  return watermarkState;
}
function saveWatermarkPreference() {
  try {
    if (window.localStorage) window.localStorage.setItem(WATERMARK_KEY, JSON.stringify({
      enabled: watermarkState.enabled, opacity: watermarkState.opacity
    }));
  } catch (_) {}
}
function applyWatermark() {
  var root = document.documentElement;
  if (!root || !root.style) return;
  root.style.setProperty('--wm-opacity', watermarkState.enabled ? String(watermarkState.opacity) : '0');
}
// 仅同步 enabled 到 components[{id:'watermark',visible}]；opacity 绝不进 settings.layout.set payload
function syncWatermarkLayout(enabled, statusEl) {
  if (!API || typeof API.post !== 'function') return Promise.resolve(null);
  return API.post('/api/op', { cmd: 'settings.layout.get', args: {} }).then(function (current) {
    var version = current && current.data && current.data.layout_version;
    if (version == null) throw new Error('layout version unavailable');
    return API.post('/api/op', {
      cmd: 'settings.layout.set',
      args: { layout_version: version, components: [{ id: 'watermark', visible: !!enabled }] }
    });
  }).then(function () {
    if (statusEl) statusEl.textContent = '布局已保存';
  }).catch(function (err) {
    if (statusEl) statusEl.textContent = '布局未同步，已使用本机保存的设置';
    return null;
  });
}
function savePreference(key, value) {
  try { if (window.localStorage) window.localStorage.setItem('forge.' + key, value); } catch (_) {}
}
function loadPreference(key, fallback) {
  try { return window.localStorage && window.localStorage.getItem('forge.' + key) || fallback; } catch (_) { return fallback; }
}
function applyPreferences() {
  if (document.documentElement && document.documentElement.setAttribute) {
    document.documentElement.setAttribute('data-theme', state.theme);
    document.documentElement.setAttribute('lang', 'zh-CN');
  }
  applyWatermark();
  var lang = $('langToggle'), theme = $('themeToggle');
  if (lang) lang.textContent = '中文';
  if (theme) theme.innerHTML = cgwIcon(state.theme === 'dark' ? 'sun' : 'moon') + ' ' + (state.theme === 'dark' ? '浅色' : '深色');
  var zh = ['平台首页','项目','批次','本地备份','经验','配方','作品','复现工作流','导演生产','工作流','复利','设置'];
  // 双语对照清单保留作对齐台账，界面固定中文（全中文友好口径）
  var en = ['Platforms','Projects','Batches','Local Backup','Knowledge','Recipes','Works','Reproduction','Production','Workflows','Flywheel','Settings'];
  var order = ['platforms','projects','batches','backup','experience','recipes','gallery','reproduction','production','workflows','flywheel','settings'];
  document.querySelectorAll('.nav-item').forEach(function (btn) {
    var ix = order.indexOf(btn.getAttribute('data-view'));
    var span = btn.querySelector('span');
    if (span && ix >= 0) span.textContent = zh[ix];
  });
  var title = $('viewTitle');
  if (title) title.textContent = VIEWS[state.currentView].title;
  var refresh = $('refreshBtn'); if (refresh) refresh.innerHTML = cgwIcon('refresh') + ' 刷新';
  var brand = document.querySelector ? document.querySelector('.brand-name') : null;
  if (brand) brand.textContent = '云GPU开发工作台';
  var search = $('searchInput');
  if (search) search.placeholder = '搜索' + VIEWS[state.currentView].title + '…';
}
function toggleLanguage() {
  state.language = state.language === 'zh' ? 'en' : 'zh';
  savePreference('language', state.language);
  applyPreferences();
  if (state.currentView === 'platforms') renderPlatformsHome();
  else if (state.currentView === 'settings') renderSettings(state.cache.settings, 'settings');
  else if (state.currentView === 'projects') {
    if (state.projectPage) openProject(state.projectPage);
    else renderProjectsHome(itemsOf('projects'));
  } else if (state.currentView === 'production') {
    if (state.productionProject) openProductionProject(state.productionProject);
    else renderProductionView();
  } else if (state.currentView === 'reproduction') renderReproductionView();
  else if (state.currentView === 'gallery') renderGalleryView();
  else renderList(state.currentView);
}
function toggleTheme() {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  savePreference('theme', state.theme);
  applyPreferences();
  if (state.currentView === 'settings') renderSettings(state.cache.settings, 'settings');
}

/* ---------- 侧栏 / 工具条 / 搜索 ---------- */
function initChrome() {
  var nav = $('nav');
  nav.addEventListener('click', function (e) {
    var btn = e.target.closest('.nav-item');
    if (!btn) return;
    loadView(btn.getAttribute('data-view'), { clearQuery: true });
    closeSidebar(true);
  });
  $('refreshBtn').addEventListener('click', function () {
    if (state.projectPage) openProject(state.projectPage);
    else if (state.currentView === 'production' && state.productionProject) openProductionProject(state.productionProject);
    else loadView(state.currentView, { first: false });
  });
  $('langToggle').addEventListener('click', toggleLanguage);
  $('themeToggle').addEventListener('click', toggleTheme);

  function openSidebar() {
    $('sidebar').classList.add('is-open');
    $('scrim').hidden = false;
    $('menuBtn').setAttribute('aria-expanded', 'true');
    var firstNavItem = nav.querySelector('.nav-item');
    if (firstNavItem) firstNavItem.focus();
  }
  function closeSidebar(restoreFocus) {
    var wasOpen = $('sidebar').classList.contains('is-open');
    $('sidebar').classList.remove('is-open');
    $('scrim').hidden = true;
    $('menuBtn').setAttribute('aria-expanded', 'false');
    if (restoreFocus && wasOpen) $('menuBtn').focus();
  }
  $('menuBtn').addEventListener('click', openSidebar);
  $('sidebarClose').addEventListener('click', function () { closeSidebar(true); });
  if ($('settingsGear')) $('settingsGear').addEventListener('click', function () { loadView('settings'); });
  if ($('deviceToggle')) $('deviceToggle').addEventListener('click', function () { document.body.classList.toggle('layout-mobile'); });
  $('scrim').addEventListener('click', function () { closeSidebar(true); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && $('sidebar').classList.contains('is-open')) {
      e.preventDefault();
      closeSidebar(true);
    }
  });

  var timer = null;
  $('searchInput').addEventListener('input', function (e) {
    state.query = e.target.value.trim();
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (state.currentView === 'experience') loadView('experience', { first: false });
      else renderList(state.currentView);
    }, 220);
  });

  // 图库点击委托：批次/配方详情里的缩略图
  $('detailPane').addEventListener('click', function (e) {
    var thumb = e.target.closest('.thumb');
    if (!thumb) return;
    var imgs = Array.prototype.map.call($('detailPane').querySelectorAll('.thumb img'), function (im) { return im.src; });
    openLightbox(imgs, parseInt(thumb.getAttribute('data-idx'), 10) || 0);
  });
}

/* ---------- 启动探测：config（token 兜底）+ health ---------- */
// 辅助探测失败时的错误态 + 重试入口（不占主列表，落在侧栏底部；复用 .retry-btn 保证 44px）
function showSidebarRetry() {
  if ($('sideRetry')) return;
  var foot = document.querySelector('.sidebar-foot');
  if (!foot) return;
  var b = document.createElement('button');
  b.id = 'sideRetry';
  b.type = 'button';
  b.className = 'retry-btn';
  b.setAttribute('aria-label', '重试连接服务');
  b.innerHTML = cgwIcon('refresh') + ' 重试连接';
  b.addEventListener('click', function () {
    b.remove();
    bootstrapConfig().then(function () {
      probeHealth();
      loadView(state.currentView, { first: false });
    });
  });
  foot.appendChild(b);
}

function bootstrapConfig() {
  return API.get('/api/config')
    .then(function (c) {
      if (c && c.token && c.token !== '***' && c.token !== '******') API.token = c.token;
      if (c && c.version) state.version = c.version;
      if (c && typeof c.review_base_url === 'string' && /^https?:\/\//i.test(c.review_base_url)) {
        state.reviewBaseUrl = c.review_base_url.replace(/\/+$/, '');
      }
    })
    .catch(function (err) {
      // 复位到服务端注入的运行时口令，记录错误态 + 重试入口；不阻塞界面
      API.token = window.FORGE_TOKEN || '';
      state.configError = errMsg(err);
      showSidebarRetry();
    });
}
function probeHealth() {
  return API.get('/api/health')
    .then(function (d) {
      $('healthDot').className = 'health-dot is-ok';
      $('healthText').textContent = '服务状态：正常' + (d && d.version ? ' v' + d.version : '');
    })
    .catch(function (err) {
      // 复位为离线错误态 + 重试入口
      $('healthDot').className = 'health-dot is-err';
      $('healthText').textContent = '服务状态：离线（' + errMsg(err) + '）';
      showSidebarRetry();
    });
}

function init() {
  state.language = loadPreference('language', 'zh');
  state.theme = loadPreference('theme', 'dark');
  readWatermarkPreference();
  if (window.renderFunctionKeys) window.renderFunctionKeys($('nav'), state.currentView);
  applyPreferences();
  initChrome();
  initLightbox();
  // Load the actual token and review base URL before enabling project writes/links.
  bootstrapConfig().then(function () {
    probeHealth();
    if (window.renderFunctionKeys) window.renderFunctionKeys($('nav'), 'gallery');
    loadView('gallery', { first: true });
  });
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
else init();
