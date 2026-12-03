'use strict';
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="session-token"]').content;
let activeId = null;
let polling = false;
async function api(path, body) {
  const options = {headers: {'X-Session-Token': token}};
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || '요청을 처리할 수 없습니다.');
  return value;
}
function showError(message) { $('error').textContent = message; $('error').hidden = false; }
function busy(value) {
  $('submit').disabled = value;
  $('url').disabled = value;
  $('format').disabled = value;
  $('consent').disabled = value;
}
async function poll() {
  if (!activeId || polling) return;
  polling = true;
  try {
    const job = await api('/api/jobs/' + activeId);
    $('message').textContent = job.message;
    if (job.percent === null) $('progress').removeAttribute('value');
    else $('progress').value = job.percent;
    if (['complete', 'error', 'cancelled'].includes(job.status)) {
      $('cancel').hidden = true;
      busy(false);
      $('stage').textContent = job.status === 'complete' ? '오디오가 준비됐어요' : job.status === 'cancelled' ? '취소됨' : '다시 시도해 주세요';
      if (job.status === 'complete') {
        $('filename').textContent = job.filename;
        $('save').href = '/file/' + activeId + '?token=' + encodeURIComponent(token);
        $('save').download = job.filename;
        $('save').hidden = false;
        $('save-hint').hidden = false;
      }
      activeId = null;
    }
  } catch (err) {
    showError('실행 프로그램 연결을 확인해 주세요. ' + err.message);
    activeId = null;
    busy(false);
    $('cancel').hidden = true;
  } finally {
    polling = false;
    if (activeId) setTimeout(poll, 900);
  }
}
$('download-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('error').hidden = true;
  $('progress-panel').hidden = true;
  $('save').hidden = true;
  $('save-hint').hidden = true;
  $('filename').textContent = '';
  $('stage').textContent = '오디오 준비 중';
  const body = {url: $('url').value.trim(), format: $('format').value, confirmed: $('consent').checked};
  busy(true);
  try {
    const result = await api('/api/jobs', body);
    activeId = result.id;
    $('progress-panel').hidden = false;
    $('cancel').hidden = false;
    poll();
  } catch (err) { showError(err.message); busy(false); }
});
$('cancel').addEventListener('click', async () => {
  if (!activeId) return;
  $('cancel').disabled = true;
  try { await api('/api/cancel/' + activeId, {}); }
  catch (err) { showError(err.message); }
  finally { $('cancel').disabled = false; }
});
api('/api/status').then(status => {
  const missing = Object.entries(status.dependencies).filter(([, ok]) => !ok).map(([name]) => name);
  if (missing.length) {
    $('dependency').textContent = '첫 설치가 필요합니다. install.cmd를 실행한 뒤 새로고침하세요. 필요한 도구: ' + missing.join(', ');
    $('dependency').hidden = false;
    $('submit').disabled = true;
  }
}).catch(err => showError(err.message));
