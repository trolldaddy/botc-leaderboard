(function (root) {
    'use strict';
    const MAX_BYTES = 3 * 1024 * 1024;
    const LIVE_ORIGIN = 'https://clocktower-live-studio.ready-dream-4717.chatgpt.site';
    const rank = (s) => (s.day - 1) * 2 + (s.phase === '白天' ? 1 : 0);
    function validate(record) {
        if (!record || record.format !== 'clocktower-full-record' || record.version !== 1 ||
            !Array.isArray(record.players) || record.players.length < 1 || record.players.length > 30 ||
            !Array.isArray(record.stages) || record.stages.length > 198) throw Error('不是支援的完整覆盤檔案。請使用直播台 HTML／JSON，或覆盤紀錄器的 JSON 存檔。');
        const seats = new Set();
        for (const p of record.players) {
            if (!Number.isInteger(p.seat) || p.seat < 1 || p.seat > 40 || seats.has(p.seat) || typeof p.name !== 'string') throw Error('玩家座號或姓名格式不正確。');
            seats.add(p.seat);
        }
        for (const s of record.stages) {
            if (!Number.isInteger(s.day) || s.day < 1 || s.day > 99 || !['夜晚', '白天'].includes(s.phase) || !Array.isArray(s.players) || !Array.isArray(s.events)) throw Error('日夜紀錄格式不正確。');
        }
        for (const s of record.stages) {
            if (typeof s.label !== 'string' || typeof (s.result || '') !== 'string' || s.players.some(n => !n || !seats.has(n.seat) || ['name','role','content'].some(f => typeof n[f] !== 'string'))) throw Error('玩家資訊或日夜標題格式不正確。');
            if (!Array.isArray(s.hiddenIdentities || []) || (s.hiddenIdentities || []).some(n => !n || !seats.has(n.seat) || typeof n.identity !== 'string')) throw Error('隱藏身分格式不正確。');
        }
        for (const events of [record.unplacedEvents || [], ...record.stages.map(s => s.events)]) if (!Array.isArray(events) || events.some(e => !e || typeof e.text !== 'string' || typeof (e.time || '') !== 'string')) throw Error('覆盤事件格式不正確。');
        if (!Array.isArray(record.rules || []) || (record.rules || []).some(r => typeof r !== 'string')) throw Error('覆盤規則格式不正確。');
        return record;
    }
    function fromRecorder(raw) {
        if (!Array.isArray(raw.players) || !Array.isArray(raw.logs) || !raw.gamePhase) throw Error('不是覆盤紀錄器的 JSON 存檔。');
        const nameOf = r => typeof r === 'string' ? r : r?.name || '';
        const stages = [], unplaced = [], openingRoles = new Map();
        const opening = raw.logs.find(log => /^(設置|準備)階段$/.test(String(log.phase || '')))?.events?.find(e => e.action === '狀態快照');
        if (typeof opening?.detail === 'string') for (const row of opening.detail.matchAll(/\[(\d+)號\]\s*.*?\s*-\s*[（(](.*?)[）)]/g)) {
            const displayed = row[2].trim(), actual = displayed.match(/實際\s*[:：]\s*(.+)$/);
            openingRoles.set(Number(row[1]), actual ? actual[1].trim() : displayed);
        }
        for (const log of raw.logs) {
            const match = String(log.phase || '').match(/第\s*(\d+)\s*(夜|天|日)/);
            const events = (log.events || []).map(e => ({time: e.time || '', text: [e.actor, e.action, e.target, e.detail].filter(Boolean).join('｜')}));
            if (!match) { unplaced.push(...events); continue; }
            const day = Number(match[1]), phase = match[2] === '夜' ? '夜晚' : '白天';
            const existing = stages.find(s => s.day === day && s.phase === phase);
            if (existing) existing.events.push(...events);
            else stages.push({day, phase, label: '第 ' + day + (phase === '夜晚' ? ' 夜' : ' 日'), result: '', players: [], hiddenIdentities: [], events});
        }
        stages.sort((a, b) => rank(a) - rank(b));
        return validate({format: 'clocktower-full-record', version: 1, source: 'botc-recorder', matchId: raw.matchId || null,
            title: raw.scriptName || '線下對局', script: raw.scriptName || '', storyteller: raw.storyteller || '',
            gameDate: raw.gameDate || '', location: raw.gameLocation === '其他' ? raw.customLocation || '' : raw.gameLocation || '',
            outcome: ['good', 'evil'].includes(raw.winner) ? {winner: raw.winner} : null,
            players: raw.players.map((p, i) => ({seat: Number(p.id) || i + 1, name: p.name || '', role: nameOf(p.role), roleId: p.role?.id || '', hiddenIdentity: p.hiddenRole || '',
                ...(typeof p.isDead === 'boolean' ? {dead: p.isDead} : {}),
                ...(p.initialRole || openingRoles.has(Number(p.id)) ? {initialRole: nameOf(p.initialRole) || openingRoles.get(Number(p.id))} : {}),
                ...(['good', 'evil'].includes(p.alignment || p.team) ? {finalAlignment: p.alignment || p.team} : {})})),
            scriptRoles: Array.isArray(raw.script) ? raw.script : [], stages, unplacedEvents: unplaced, rules: [],
            notice: '由覆盤紀錄器存檔匯入。原始事件完整保留；請核對實際角色、勝負與玩家狀態。', recorderState: raw});
    }
    function parse(text) {
        if (typeof text !== 'string' || new TextEncoder().encode(text).length > MAX_BYTES) throw Error('檔案請小於 3 MB。');
        let source = text.replace(/^\uFEFF/, '').trim();
        if (source.startsWith('<')) {
            const found = [];
            for (const match of source.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi)) {
                const attr = name => match[1].match(new RegExp('(?:^|\\s)' + name + '\\s*=\\s*["\x27]([^"\x27]*)["\x27]', 'i'))?.[1];
                if (attr('id') === 'clocktower-record' && attr('type')?.toLowerCase() === 'application/json') found.push(match[2]);
            }
            if (found.length !== 1) throw Error('HTML 中找不到唯一的完整覆盤資料。請重新從直播台下載 HTML。');
            source = found[0];
        }
        let raw;
        try { raw = JSON.parse(source); } catch { throw Error('覆盤資料無法解析，檔案可能不完整。'); }
        return raw.format === 'clocktower-full-record' ? validate(raw) : fromRecorder(raw);
    }
    function replayURL(input) {
        let url; try { url = new URL(input.trim()); } catch { throw Error('請貼上直播台的完整覆盤分享網址。'); }
        const live = url.origin === LIVE_ORIGIN && /^\/replay\/[a-f0-9-]{36}\/?$/.test(url.pathname);
        const grimoire = url.origin === 'https://botc.larplus.com' && /^\/matches\/[1-9]\d*\/replay\/?$/.test(url.pathname);
        if ((!live && !grimoire) || url.username || url.password || url.search || url.hash) throw Error('請使用直播台或魔典的完整覆盤分享網址，不是管理或 OBS 連結。');
        return {share: url.origin + url.pathname.replace(/\/$/, ''), api: url.origin + '/api' + url.pathname.replace(/\/$/, '')};
    }
    async function fetchURL(input) {
        const urls = replayURL(input), response = await fetch(urls.api, {credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(15000)});
        if (!response.ok) throw Error(response.status === 404 ? '覆盤尚未公開或已失效，請在勝利揭曉後再匯入。' : '暫時無法讀取覆盤，請稍後再試。');
        const reader = response.body.getReader(), decoder = new TextDecoder(); let text = '', size = 0;
        try { for (;;) { const {done, value} = await reader.read(); if (done) break; size += value.byteLength; if (size > MAX_BYTES) throw Error('覆盤資料超過 3 MB。'); text += decoder.decode(value, {stream: true}); } text += decoder.decode(); }
        finally { await reader.cancel().catch(() => {}); }
        return {record: parse(text), sourceURL: urls.share};
    }
    function toText(record) {
        const lines = ['劇本名稱：' + record.script, '說書人：' + (record.storyteller || ''), '勝利陣營：' + (record.outcome?.winner === 'good' ? '善良' : record.outcome?.winner === 'evil' ? '邪惡' : '尚未記錄'), '', record.notice || ''];
        for (const s of [...record.stages].sort((a, b) => rank(a) - rank(b))) {
            lines.push('', '=== ' + s.label + ' ===', '階段結果：' + (s.result || '未記錄'));
            for (const p of s.players) lines.push(p.seat + ' 號・' + p.name + '【' + p.role + '】：' + p.content);
            for (const p of s.hiddenIdentities || []) lines.push('隱藏身分：' + p.seat + ' 號・' + p.name + '：' + (p.identity || '無'));
            for (const e of s.events) lines.push((e.time ? '[' + e.time + '] ' : '') + e.text);
        }
        for (const e of record.unplacedEvents || []) lines.push((e.time || '') + ' ' + e.text);
        for (const p of record.players) if (p.supplement) lines.push(p.seat + ' 號補充：' + p.supplement);
        return lines.join('\n');
    }
    function map(record) {
        validate(record); const stages = [...record.stages].sort((a, b) => rank(a) - rank(b)), warnings = new Set();
        const confirmed = record.recordedMatch;
        const players = [...record.players].sort((a, b) => a.seat - b.seat).map(p => {
            const saved = confirmed?.players?.find(x => x.seat_number === p.seat);
            const first = stages.find(s => s.day === 1 && s.phase === '夜晚');
            const note = first?.players.find(n => n.seat === p.seat);
            const initialHidden = first?.hiddenIdentities?.find(n => n.seat === p.seat)?.identity;
            const initial = saved?.initial_character || p.initialRole || initialHidden || (note?.roleSource !== 'unknown' && note?.role !== '當時角色未記錄' ? note?.role : '') || '';
            const final = saved?.final_character || p.hiddenIdentity || (p.role === '尚未指派' ? '' : p.role) || '';
            const alignment = saved?.alignment || p.finalAlignment || '';
            const survived = typeof saved?.survived === 'boolean' ? saved.survived : typeof p.dead === 'boolean' ? !p.dead : null;
            if (!initial) warnings.add('部分玩家缺少初始角色，請補齊；不會拿最後角色代替。');
            if (initial && !saved && !p.initialRole) warnings.add('初始角色依首夜的角色／隱藏身分紀錄帶入，請核對是否為實際開局角色。');
            if (!alignment) warnings.add('來源未明記部分玩家的最終陣營，請核對後選擇。');
            if (survived === null) warnings.add('來源未明記部分玩家的最終生死，請核對後選擇。');
            return {seat: p.seat, seat_number: p.seat, name: saved?.name || p.name, initial_character: initial, final_character: final, alignment, survived, status: survived === null ? '' : survived ? 'alive' : 'dead', unknownAllowed: true};
        });
        const date = confirmed?.date || record.gameDate || '';
        if (!date) warnings.add('來源沒有對局日期，請自行填寫；不使用匯出日期代替。');
        if (!record.outcome?.winner && !confirmed?.winning_team) warnings.add('尚未記錄勝利陣營，請確認遊戲已結束。');
        if (record.source === 'botc-recorder' && !record.matchId) warnings.add('舊版紀錄器存檔沒有固定場次編號，僅能防止相同檔案重複錄入。');
        return {script: confirmed?.script || record.script || '', date, location: confirmed?.location || record.location || '', storyteller: confirmed?.storyteller || record.storyteller || '', winner: confirmed?.winning_team || record.outcome?.winner || '', replay_log: toText(record), players, warnings: [...warnings]};
    }
    root.BotcReplayRecord = Object.freeze({parse, validate, replayURL, fetchURL, map, toText, MAX_BYTES});
})(window);
