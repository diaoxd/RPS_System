// v4: 手动提取字符串数组 + 原始解码函数
const fs = require('fs');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
const script = scriptMatch[1];

// ======== 从原始代码中复制核心解码函数 ========

// custom base64 + URL decode
function _0x186360(_0x1e560a) {
    const _0x313ecb = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/=';
    let _0x3729fa = '', _0x3478b7 = '';
    for (let _0xfd7ac9 = 0x0, _0x5343e8, _0xd3040c, _0x3fe1b7 = 0x0; _0xd3040c = _0x1e560a.charAt(_0x3fe1b7++); ~_0xd3040c && (_0x5343e8 = _0xfd7ac9 % 0x4 ? _0x5343e8 * 0x40 + _0xd3040c : _0xd3040c, _0xfd7ac9++ % 0x4) ? _0x3729fa += String.fromCharCode(0xff & _0x5343e8 >> (-0x2 * _0xfd7ac9 & 0x6)) : 0x0) {
        _0xd3040c = _0x313ecb.indexOf(_0xd3040c);
    }
    for (let _0x37fd8d = 0x0, _0x14a2e7 = _0x3729fa.length; _0x37fd8d < _0x14a2e7; _0x37fd8d++) {
        _0x3478b7 += '%' + ('00' + _0x3729fa.charCodeAt(_0x37fd8d).toString(0x10)).slice(-0x2);
    }
    return decodeURIComponent(_0x3478b7);
}

// RC4 decrypt
function _0x2f06da(_0x312f8e, _0x199311) {
    let _0x4ba3aa = [], _0x549a8d = 0x0, _0x43abe1, _0x17409f = '';
    _0x312f8e = _0x186360(_0x312f8e);
    let _0x4066b0;
    for (_0x4066b0 = 0x0; _0x4066b0 < 0x100; _0x4066b0++) {
        _0x4ba3aa[_0x4066b0] = _0x4066b0;
    }
    for (_0x4066b0 = 0x0; _0x4066b0 < 0x100; _0x4066b0++) {
        _0x549a8d = (_0x549a8d + _0x4ba3aa[_0x4066b0] + _0x199311.charCodeAt(_0x4066b0 % _0x199311.length)) % 0x100;
        _0x43abe1 = _0x4ba3aa[_0x4066b0];
        _0x4ba3aa[_0x4066b0] = _0x4ba3aa[_0x549a8d];
        _0x4ba3aa[_0x549a8d] = _0x43abe1;
    }
    _0x4066b0 = 0x0;
    _0x549a8d = 0x0;
    for (let _0x541bf4 = 0x0; _0x541bf4 < _0x312f8e.length; _0x541bf4++) {
        _0x4066b0 = (_0x4066b0 + 0x1) % 0x100;
        _0x549a8d = (_0x549a8d + _0x4ba3aa[_0x4066b0]) % 0x100;
        _0x43abe1 = _0x4ba3aa[_0x4066b0];
        _0x4ba3aa[_0x4066b0] = _0x4ba3aa[_0x549a8d];
        _0x4ba3aa[_0x549a8d] = _0x43abe1;
        _0x17409f += String.fromCharCode(_0x312f8e.charCodeAt(_0x541bf4) ^ _0x4ba3aa[(_0x4ba3aa[_0x4066b0] + _0x4ba3aa[_0x549a8d]) % 0x100]);
    }
    return _0x17409f;
}

// ======== 提取字符串数组 ========
// 从 _0x1c80 函数体中提取所有单引号字符串
// 策略: 找到 function _0x1c80 和它后面的 }; 然后提取所有 '...'

const idx1c80 = script.indexOf('function _0x1c80(){');
const after1c80 = script.substring(idx1c80);
// 找到函数结束: 函数以 }; 结尾
const endMatch = after1c80.match(/\};/);
const funcBody = after1c80.substring(0, after1c80.indexOf('};') + 2);

console.log(`_0x1c80 函数体长度: ${funcBody.length}`);

// 提取所有单引号字符串
const stringRegex = /'([^'\\]*(?:\\.[^'\\]*)*)'/g;
const rawStrings = [];
let sm;
while ((sm = stringRegex.exec(funcBody)) !== null) {
    rawStrings.push(sm[1]);
}

console.log(`提取到 ${rawStrings.length} 个字符串`);

// 第一个是 'jsjiami.com.v7' 标记
console.log(`[0] = ${rawStrings[0]}`);
console.log(`[1] = ${rawStrings[1].substring(0, 40)}...`);
console.log(`[2] = ${rawStrings[2].substring(0, 40)}...`);

// ======== 收集所有调用并解码 ========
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

console.log(`\n找到 ${calls.size} 个唯一调用\n`);

const table = {};
const errors = [];

for (const [ck, {idx, key}] of calls) {
    const arrIdx = idx - BASE;
    if (arrIdx < 0 || arrIdx >= rawStrings.length) {
        table[ck] = `[RANGE_ERR:${arrIdx}/${rawStrings.length}]`;
        errors.push(ck);
        continue;
    }
    try {
        const decrypted = _0x2f06da(rawStrings[arrIdx], key);
        table[ck] = decrypted;
    } catch(e) {
        table[ck] = `[DECODE_ERR:${e.message}]`;
        errors.push(ck);
    }
}

// ======== 输出 ========
console.log('========== 所有解密结果 ==========');
const sorted = [...Object.entries(table)].sort((a, b) => {
    const ai = parseInt(a[0].split('|')[0]);
    const bi = parseInt(b[0].split('|')[0]);
    return ai - bi;
});
for (const [ck, val] of sorted) {
    const [idx, key] = ck.split('|');
    console.log(`0x${parseInt(idx).toString(16).padStart(3)} | ${key.padEnd(6)} => ${val}`);
}

if (errors.length) {
    console.log(`\n${errors.length} 个解码错误`);
    for (const e of errors.slice(0, 10)) console.log(`  ${e}`);
}

console.log('\n========== 关键URL/API ==========');
const kw = ['http', 'api', 'kpl', 'stock', 'plate', 'sector', 'tdx', '.com', '.cn', '/', 'fetch', 'json', 'data-', 'code', 'web', 'call', 'kapan'];
for (const [ck, val] of sorted) {
    if (kw.some(k => val.toLowerCase().includes(k))) {
        console.log(`  ${val}`);
    }
}

// 保存
let out = '';
for (const [ck, val] of sorted) out += `${ck} => ${val}\n`;
fs.writeFileSync('c:/tool/RPS市场分析系统/kpl_string_table.txt', out, 'utf-8');
console.log('\n完成!');
