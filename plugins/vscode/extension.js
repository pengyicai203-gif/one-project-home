'use strict';

const vscode = require('vscode');
const { execFile } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

let output;

function expandHome(value) {
  if (!value) return value;
  if (value === '~') return os.homedir();
  if (value.startsWith('~/') || value.startsWith('~\\')) {
    return path.join(os.homedir(), value.slice(2));
  }
  return value;
}

function config() {
  const cfg = vscode.workspace.getConfiguration('aiWorkspaceManager');
  return {
    workspacePath: expandHome(cfg.get('workspacePath') || '~/AI-Workspace'),
    awmPath: expandHome(cfg.get('awmPath') || ''),
    pythonPath: cfg.get('pythonPath') || 'python3',
    downloadDir: expandHome(cfg.get('downloadDir') || '~/Downloads'),
    searchLimit: Math.max(1, Math.min(50, Number(cfg.get('searchLimit')) || 10)),
  };
}

function awmInvocation(cfg, args) {
  // Prefer an explicit awm.py path. Fall back to `awm` on PATH.
  if (cfg.awmPath) {
    return { command: cfg.pythonPath, args: [cfg.awmPath, ...args] };
  }
  return { command: 'awm', args };
}

function runAwm(args, options = {}) {
  const cfg = config();
  const invocation = awmInvocation(cfg, args);
  return new Promise((resolve) => {
    execFile(
      invocation.command,
      invocation.args,
      { timeout: options.timeout || 120000, maxBuffer: 4 * 1024 * 1024 },
      (error, stdout, stderr) => {
        resolve({
          code: error && typeof error.code === 'number' ? error.code : error ? 1 : 0,
          stdout: stdout || '',
          stderr: stderr || '',
          error,
        });
      }
    );
  });
}

function showOutput(title, text) {
  output.clear();
  output.appendLine(title);
  output.appendLine('');
  output.append(text || '(无输出)');
  if (text && !text.endsWith('\n')) output.appendLine('');
  output.show(true);
}

function sensitiveLine(data) {
  const sw = data && data.sensitive_workspace;
  if (!sw) return '';
  const inner = Number(sw.inner_count || 0);
  const outer = Number(sw.outer_count || 0);
  return `敏感工作区：内区 ${inner} 个（绝密，禁止访问）、外区 ${outer} 个（须用户单文件授权）；只显示计数，不显示名称/路径。`;
}

function humanBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

async function runJsonCommand(command, extraArgs = []) {
  const cfg = config();
  const result = await runAwm([command, cfg.workspacePath, ...extraArgs, '--json']);
  let data = null;
  try {
    data = JSON.parse(result.stdout);
  } catch (_) {
    // doctor may return exit code 1 with valid JSON; handled above.
    // Other failures return Chinese text on stderr.
  }
  if (!data) {
    const detail = (result.stderr || result.stdout || 'awm 命令没有返回结果').trim();
    showOutput(`AI Workspace ${command} 失败`, detail + '\n\n下一步：检查设置里的 workspacePath、awmPath、pythonPath；工作区需先运行 awm init。');
    vscode.window.showErrorMessage('AI Workspace 命令失败，详情见输出面板。');
    return null;
  }
  return { cfg, data, result };
}

async function commandSearch() {
  const keyword = await vscode.window.showInputBox({
    title: 'AI Workspace 查文件',
    prompt: '输入文件名或项目名关键词（留空看最近文件）',
    placeHolder: '例如 tracker、示例项目、invoice',
  });
  if (keyword === undefined) return;

  const cfg = config();
  const args = ['--limit', String(cfg.searchLimit)];
  if (keyword.trim()) args.push('--keyword', keyword.trim());
  const got = await runJsonCommand('search', args);
  if (!got) return;
  const { data } = got;
  const results = Array.isArray(data.results) ? data.results : [];

  const lines = [`找到 ${results.length} 条（敏感工作区永不返回名称/路径）`, ''];
  for (const item of results) {
    lines.push(`[${item.project || '待归类'}] ${item.name} · ${item.type || ''} · ${humanBytes(item.size)}`);
    lines.push(`  ${item.path}`);
  }
  const sw = sensitiveLine(data);
  if (sw) lines.push('', sw);
  showOutput('AI Workspace 查文件', lines.join('\n'));

  if (!results.length) {
    vscode.window.showInformationMessage('索引里没有找到匹配文件。');
    return;
  }

  const picked = await vscode.window.showQuickPick(
    results.map((item) => ({
      label: item.name,
      description: `${item.project || '待归类'} · ${item.type || ''}`,
      detail: item.path,
      item,
    })),
    { title: '选择要打开的文件（Esc 取消）', matchOnDescription: true, matchOnDetail: true }
  );
  if (!picked) return;

  const rel = String(picked.item.path || '');
  // Defensive guard: never open anything under the sensitive workspace,
  // even if a future CLI version changes its output.
  if (rel.split(/[\\/]/).includes('敏感工作区')) {
    vscode.window.showErrorMessage('敏感工作区文件禁止从插件打开。');
    return;
  }
  const fullPath = path.isAbsolute(rel) ? rel : path.join(cfg.workspacePath, rel);
  if (!fs.existsSync(fullPath)) {
    vscode.window.showWarningMessage('索引路径已失效。建议运行“AI Workspace: 健康检查”，再按提示 sync。');
    return;
  }
  const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(fullPath));
  await vscode.window.showTextDocument(doc, { preview: true });
}

async function commandStatus() {
  const got = await runJsonCommand('status');
  if (!got) return;
  const data = got.data;
  const lines = [
    `工作区：${data.workspace || got.cfg.workspacePath}`,
    `项目 ${data.project_count || 0} 个 | 文件 ${data.file_count || 0} 个 | 待归类 ${data.pending_count || 0} 个` +
      (data.lost_count ? ` | 丢失 ${data.lost_count} 个` : ''),
    '',
  ];
  for (const project of data.projects || []) {
    lines.push(`  ${project.name}：${project.file_count} 个文件`);
  }
  const installers = data.installers || {};
  const duplicates = data.duplicates || {};
  lines.push('', `软件安装包：${installers.count || 0} 个，共 ${humanBytes(installers.total_bytes)}`);
  lines.push(`重复文件：${duplicates.count || 0} 个，可省 ${humanBytes(duplicates.save_bytes)}`);
  const sw = sensitiveLine(data);
  if (sw) lines.push(sw);
  if (Array.isArray(data.recent_changes) && data.recent_changes.length) {
    lines.push('', '最近变化：');
    for (const item of data.recent_changes) {
      lines.push(`  ${item.updated || ''} [${item.project || '待归类'}] ${item.path}`);
    }
  }
  showOutput('AI Workspace 状态', lines.join('\n'));
  vscode.window.showInformationMessage(
    `AI Workspace：${data.project_count || 0} 个项目，${data.file_count || 0} 个文件，待归类 ${data.pending_count || 0} 个。`
  );
}

async function commandDoctor() {
  const got = await runJsonCommand('doctor');
  if (!got) return;
  const data = got.data;
  const mark = { ok: '✓', warn: '!', error: '✗' };
  const lines = [`工作区：${data.workspace || got.cfg.workspacePath}`, ''];
  for (const check of data.checks || []) {
    lines.push(`[${mark[check.status] || '?'}] ${check.name}：${check.detail || ''}`);
    if (check.suggestion && check.status !== 'ok') {
      lines.push(`    下一步：${check.suggestion}`);
    }
  }
  const summary = data.summary || {};
  lines.push('', `结果：正常 ${summary.ok || 0} 项、提醒 ${summary.warn || 0} 项、问题 ${summary.error || 0} 项。`);
  showOutput('AI Workspace 健康检查', lines.join('\n'));
  const okCount = summary.ok || 0;
  const warnCount = summary.warn || 0;
  const errorCount = summary.error || 0;
  if (errorCount > 0) {
    vscode.window.showWarningMessage(
      `AI Workspace 健康检查发现 ${errorCount} 项问题、${warnCount} 项提醒，详情见输出面板。`);
  } else if (warnCount > 0) {
    vscode.window.showWarningMessage(
      `AI Workspace 健康检查完成：正常 ${okCount} 项、提醒 ${warnCount} 项、问题 0 项，详情见输出面板。`);
  } else {
    vscode.window.showInformationMessage('AI Workspace 健康检查完成：没有发现问题。');
  }
}

async function commandIngest() {
  const cfg = config();
  const choice = await vscode.window.showWarningMessage(
    `将扫描下载目录并自动归档文件：\n${cfg.downloadDir}\n\n敏感文件进内区，重复/安装包/项目文件自动归位，判断不了进待归类。可用 awm undo 撤销本批。`,
    { modal: true },
    '开始归档'
  );
  if (choice !== '开始归档') return;

  const result = await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: 'AI Workspace 正在归档下载目录…' },
    () => runAwm(['ingest', cfg.workspacePath, cfg.downloadDir], { timeout: 10 * 60 * 1000 })
  );
  const text = [result.stdout, result.stderr].filter(Boolean).join('\n').trim();
  showOutput('AI Workspace 归档下载目录', text || '(无输出)');
  if (result.code === 0) {
    vscode.window.showInformationMessage('归档完成，详情见输出面板。');
  } else {
    vscode.window.showErrorMessage('归档失败，详情见输出面板。');
  }
}

function activate(context) {
  output = vscode.window.createOutputChannel('AI Workspace Manager');
  context.subscriptions.push(
    output,
    vscode.commands.registerCommand('aiWorkspaceManager.search', commandSearch),
    vscode.commands.registerCommand('aiWorkspaceManager.status', commandStatus),
    vscode.commands.registerCommand('aiWorkspaceManager.doctor', commandDoctor),
    vscode.commands.registerCommand('aiWorkspaceManager.ingest', commandIngest)
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
