(function () {
    'use strict';
    const $ = id => document.getElementById(id);
    const helpers = window.BotcReplayRecord;
    let pending = null, serial = 0;
    const message = text => { if ($('replay-import-status')) $('replay-import-status').textContent = text; };
    async function duplicate(record) {
        const response = await fetch((window.API_BASE || '') + '/api/replay-imports/check', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({record})});
        if (response.status === 401 || response.status === 403) return {exists: false, unchecked: true};
        if (!response.ok) throw Error('無法檢查重複場次，請稍後重試。');
        return response.json();
    }
    function renderApplied(state) {
        if (!$('replay-import-review')) return;
        $('replay-import-review').hidden = !state;
        $('replay-reviewed').checked = false;
        $('replay-update-existing').checked = false;
        $('replay-update-label').hidden = !state?.duplicate?.exists || !state.duplicate.can_update;
        $('replay-applied-status').textContent = !state ? '' : state.duplicate?.exists ? (state.duplicate.can_update ? '此場已錄入。核對後勾選「更新原對局」，會替換原戰績，不新增場數。' : '此場已由其他帳號錄入，不能重複新增或覆寫。') : state.duplicate?.unchecked ? '登入後可檢查是否已錄入；提交時仍會再次防止重複。' : '完整覆盤已帶入。請核對下方資料後提交。';
    }
    window.renderReplayImportState = renderApplied;
    async function preview(record, sourceURL = '', ticket = ++serial) {
        const mapped = helpers.map(record);
        message('正在檢查場次…');
        const existing = await duplicate(record);
        if (ticket !== serial || !$('replay-import-preview')) return;
        pending = {record, mapped, sourceURL, duplicate: existing};
        $('replay-preview-title').textContent = mapped.script || '未填劇本';
        $('replay-preview-summary').textContent = record.players.length + ' 位玩家、' + record.stages.length + ' 個日夜。套用後仍需核對，再提交戰績。';
        const warnings = $('replay-preview-warnings'); warnings.replaceChildren();
        for (const text of mapped.warnings) { const li = document.createElement('li'); li.textContent = text; warnings.append(li); }
        if (existing.exists) { const li = document.createElement('li'); li.textContent = existing.can_update ? '這場已經錄入。可在核對後更新原對局，不會重複計算。' : '這場已由其他帳號錄入；套用可供查看，但不能再提交或覆寫。'; warnings.append(li); }
        const body = $('replay-preview-players'); body.replaceChildren();
        for (const p of mapped.players) { const row = document.createElement('tr'); for (const text of [p.seat, p.name, p.initial_character || '待確認', p.final_character || '待確認', p.alignment === 'good' ? '善良' : p.alignment === 'evil' ? '邪惡' : '待確認', p.survived === null ? '待確認' : p.survived ? '存活' : '死亡']) { const cell = document.createElement('td'); cell.textContent = text; row.append(cell); } body.append(row); }
        message('已讀取，請先預覽。'); $('replay-import-preview').showModal();
    }
    $('replay-import-url-button').onclick = async () => {
        const button = $('replay-import-url-button'); if (button.disabled) return; button.disabled = true; const ticket = ++serial; message('讀取公開覆盤中…');
        try { const data = await helpers.fetchURL($('replay-import-url').value); await preview(data.record, data.sourceURL, ticket); }
        catch (e) { message(e.message === 'Failed to fetch' ? '連線失敗，請確認是已公開的覆盤網址，或改用下載 HTML 匯入。' : e.message); }
        finally { button.disabled = false; }
    };
    const oldImportFile = window.importFile;
    window.importFile = async input => {
        const file = input.files?.[0]; if (!file) return;
        if (/\.txt$/i.test(file.name)) { window.setReplayImportState(null); return oldImportFile(input); }
        const ticket = ++serial; message('讀取檔案中…');
        try { if (file.size > helpers.MAX_BYTES) throw Error('檔案請小於 3 MB。'); await preview(helpers.parse(await file.text()), '', ticket); }
        catch (e) { message(e.message); }
        finally { input.value = ''; }
    };
    $('replay-preview-close').onclick = () => { serial++; pending = null; $('replay-import-preview').close(); };
    $('replay-preview-apply').onclick = () => {
        if (!pending) return;
        if ([...document.querySelectorAll('.p-name')].some(el => el.value.trim()) && !confirm('套用會取代目前表單草稿。確定使用這份覆盤？')) return;
        const data = pending;
        window.restoreDraft({...data.mapped, replay_import: {record: data.record, sourceURL: data.sourceURL, duplicate: data.duplicate}});
        window.saveDraft(); $('replay-import-preview').close(); pending = null;
        message('已套用，請核對下方表單。'); $('record-form').scrollIntoView({behavior: 'smooth', block: 'start'});
    };
    $('replay-recheck').onclick = async () => {
        const current = window.getReplayImportState(); if (!current) return;
        try { const result = await duplicate(current.record); window.setReplayImportState({...current, duplicate: result}); window.saveDraft(); }
        catch (e) { message(e.message); }
    };
    $('replay-role-suggestions').onclick = () => {
        const state = window.getReplayImportState(); if (!state || !confirm('依角色分類帶入陣營建議，仍需核對角色轉變或轉陣營。確定帶入？')) return;
        const roles = [...(state.record.scriptRoles || []), ...(window.MASTER_ROLE_DB || [])];
        document.querySelectorAll('.player-row').forEach(row => { const name = row.querySelector('.p-final').value.trim(), role = roles.find(r => [r.name, r.id, ...(r.aliases || [])].includes(name)); const team = role?.team; if (['townsfolk', 'outsider', 'minion', 'demon'].includes(team)) row.querySelector('.p-team').value = ['minion', 'demon'].includes(team) ? 'evil' : 'good'; });
        $('replay-reviewed').checked = false; window.saveDraft();
    };
    document.getElementById('record-form').addEventListener('input', event => { if (event.target.id !== 'replay-reviewed' && $('replay-reviewed')) $('replay-reviewed').checked = false; });
    renderApplied(window.getReplayImportState());
})();
