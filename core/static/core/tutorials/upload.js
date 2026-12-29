/* Native admin form with actual upload progress; no video bytes enter JS memory. */
document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('#tutorial_form');
  if (!form) return;
  const status = document.createElement('div');
  status.className = 'tutorial-upload-status';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  const label = document.createElement('span');
  const progress = document.createElement('progress');
  progress.max = 100;
  status.append(label, progress);
  form.querySelector('.submit-row')?.before(status);
  let busy = false;
  form.addEventListener('submit', (event) => {
    if (busy) { event.preventDefault(); return; }
    const files = Array.from(form.querySelectorAll('input[type=file]'));
    if (!files.some(input => input.files.length)) return;
    event.preventDefault();
    const data = new FormData(form);
    if (event.submitter?.name) data.append(event.submitter.name, event.submitter.value);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', form.action || window.location.href);
    busy = true;
    status.hidden = false;
    label.textContent = '正在上传，请保持页面打开…';
    progress.value = 0;
    const buttons = form.querySelectorAll('input[type=submit], button[type=submit]');
    buttons.forEach(button => button.disabled = true);
    const reset = () => { busy = false; buttons.forEach(button => button.disabled = false); };
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        progress.value = Math.round(e.loaded / e.total * 100);
        label.textContent = progress.value === 100 ? '上传完成，正在校验并保存…' : `正在上传 ${progress.value}%`;
      }
    };
    xhr.onload = () => {
      reset();
      if (xhr.status >= 200 && xhr.status < 300) {
        if (xhr.responseURL !== (form.action || window.location.href)) {
          window.location.assign(xhr.responseURL);
        } else {
          // Render Django's validation errors and preserve its normal admin workflow.
          document.open(); document.write(xhr.responseText); document.close();
        }
      } else {
        label.textContent = xhr.status === 413 ? '上传失败：文件超过服务器允许的大小，请联系管理员调整上传限制。' : `上传失败（HTTP ${xhr.status}），请重试。`;
      }
    };
    xhr.onerror = () => { reset(); label.textContent = '上传中断，请检查网络后重试。'; };
    xhr.onabort = () => { reset(); label.textContent = '上传已取消。'; };
    xhr.send(data);
  });
  window.addEventListener('beforeunload', event => { if (busy) { event.preventDefault(); event.returnValue = ''; } });
  status.hidden = true;
});
