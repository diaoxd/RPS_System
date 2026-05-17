// v6: 用Node.js做括号匹配提取函数
const fs = require('fs');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

// ======== 核心解码函数 ========
function b64url(s) {
    const cset = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/=';
    let bin = '', out = '';
    let buf = 0, bits = 0;
    for (let i = 0; i < s.length; i++) {
        const idx = cset.indexOf(s[i]);
        if (idx === -1) continue;
        if (idx === 64) break;
        buf = (buf << 6) | idx;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            bin += String.fromCharCode((buf >> bits) & 0xFF);
            buf &= (1 << bits) - 1;
        }
    }
    for (let i = 0; i < bin.length; i++) {
        out += '%' + ('00' + bin.charCodeAt(i).toString(16)).slice(-2);
    }
    return decodeURIComponent(out);
}

function rc4(data, key) {
    const S = Array.from({length: 256}, (_, i) => i);
    let j = 0;
    for (let i = 0; i < 256; i++) {
        j = (j + S[i] + key.charCodeAt(i % key.length)) % 256;
        [S[i], S[j]] = [S[j], S[i]];
    }
    let result = '', i = 0; j = 0;
    for (let k = 0; k < data.length; k++) {
        i = (i + 1) % 256;
        j = (j + S[i]) % 256;
        [S[i], S[j]] = [S[j], S[i]];
        result += String.fromCharCode(data.charCodeAt(k) ^ S[(S[i] + S[j]) % 256]);
    }
    return result;
}

function decode(encrypted, key) {
    return rc4(b64url(encrypted), key);
}

// ======== 提取 _0x1c80 函数 ========
const pos = script.indexOf('function _0x1c80(){');
console.log(`_0x1c80 at position ${pos}`);

// 从 { 开始计算深度
const funcStart = pos + 'function _0x1c80(){'.length - 1; // 指向 {
let depth = 0;
let funcEnd = -1;
for (let i = funcStart; i < script.length; i++) {
    if (script[i] === '{') depth++;
    else if (script[i] === '}') {
        depth--;
        if (depth === 0) {
            funcEnd = i + 1;
            break;
        }
    }
}

if (funcEnd === -1) {
    console.log('ERROR: 找不到闭合括号');
    process.exit(1);
}

const funcBody = script.substring(pos, funcEnd);
console.log(`函数体: ${funcBody.length} 字符`);
console.log(`头部: ${funcBody.substring(0, 120)}`);
console.log(`尾部: ${funcBody.substring(funcBody.length - 80)}`);

// 保存
fs.writeFileSync('c:/tool/RPS市场分析系统/_0x1c80_func.js', funcBody, 'utf-8');

// ======== 执行 _0x1c80 获取数组 ========
try {
    const getArray = new Function('_0xod7', funcBody + '; return _0x1c80();');
    const stringArray = getArray('jsjiami.com.v7');
    console.log(`\n字符串数组: ${stringArray.length} 个元素`);
    console.log(`[0] = ${stringArray[0]}`);
    console.log(`[1] = ${stringArray[1]}`);
    console.log(`[2] = ${stringArray[2]}`);
    console.log(`[last] = ${stringArray[stringArray.length - 1]}`);

    // ======== 解码所有调用 ========
    const BASE = 0x1e5;
    const callRegex = /_0x\w+\(0x([0-9a-fA-F]+)\s*,\s*'([^']*)'\)/g;
    const calls = new Map();
    let cm;
    while ((cm = callRegex.exec(script)) !== null) {
        const idx = parseInt(cm[1], 16);
        const key = cm[2];
        const ck = `${idx}|${key}`;
        if (!calls.has(ck)) calls.set(ck, {idx, key});
    }

    console.log(`\n${calls.size} 个唯一调用，解码中...\n`);

    const table = {};
    let ok = 0, bad = 0;

    for (const [ck, {idx, key}] of calls) {
        const arrIdx = idx - BASE;
        if (arrIdx < 0 || arrIdx >= stringArray.length) {
            table[ck] = `[BAD_IDX:${arrIdx}]`;
            bad++;
            continue;
        }
        try {
            table[ck] = decode(stringArray[arrIdx], key);
            ok++;
        } catch(e) {
            table[ck] = `[ERR:${e.message}]`;
            bad++;
        }
    }

    console.log(`成功: ${ok}, 失败: ${bad}\n`);

    // 输出
    console.log('========== 解密结果 ==========');
    const sorted = Object.entries(table).sort((a, b) => {
        return parseInt(a[0]) - parseInt(b[0]);
    });
    for (const [ck, val] of sorted) {
        const idx = parseInt(ck.split('|')[0]);
        console.log(`0x${idx.toString(16).padStart(3)} | ${ck.split('|')[1].padEnd(6)} => ${val}`);
    }

    // 关键API
    console.log('\n========== 关键URL/API ==========');
    for (const [ck, val] of sorted) {
        if (!val.startsWith('[')) {
            const l = val.toLowerCase();
            if (['http', 'api', 'kpl', 'stock', 'plate', 'sector', 'tdx', '.com', '.cn', '/', 'fetch', 'json', 'data-', 'code', 'web', 'call', 'kapan', 'url', 'href', 'location'].some(k => l.includes(k))) {
                console.log(`  ${val}`);
            }
        }
    }

    // 保存
    let out = '';
    for (const [ck, val] of sorted) out += `${ck} => ${val}\n`;
    fs.writeFileSync('c:/tool/RPS市场分析系统/kpl_string_table.txt', out, 'utf-8');
    console.log('\n完成!');

} catch(e) {
    console.log(`执行错误: ${e.message}`);
    console.log(e.stack);
}
