// v5: 直接eval执行_0x1c80函数获取字符串数组
const fs = require('fs');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

// ======== 从原始代码中复制核心解码函数 ========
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

// ======== 用Function构造器在隔离作用域中执行 _0x1c80 ========
// 提取 _0x1c80 函数体 (从 "const _0x5a077e=" 到 最后的 "}")
const idxStart = script.indexOf('function _0x1c80(){');
const afterFunc = script.substring(idxStart);

// 找到函数体的起始 {
const bodyStart = afterFunc.indexOf('{') + 1;

// 函数体结束: 找到匹配的闭合 } (即最后的 }; 前面的 })

// 策略: 从函数开始位置，找到最后的 };
// 实际代码: function _0x1c80(){ ... };\n_0x1c80=function(){...};...
// 我们要的是第一个函数

// 简单方法: 找到函数定义后的第一个 };
const funcEnd = afterFunc.indexOf('};');
const fullFunc = afterFunc.substring(0, funcEnd + 2);

console.log(`_0x1c80 函数长度: ${fullFunc.length}`);

// 现在执行这个函数来获取字符串数组
// 注意: 需要在全局作用域有 _0xod7 变量
var _0xod7 = 'jsjiami.com.v7';

// 使用 Function 构造器来避免污染当前作用域
const getArray = new Function(fullFunc + '; return _0x1c80();');
const stringArray = getArray();

console.log(`字符串数组长度: ${stringArray.length}`);
console.log(`[0] = ${stringArray[0]}`);
console.log(`[1] = ${stringArray[1].substring(0, 50)}...`);
console.log(`[2] = ${stringArray[2].substring(0, 50)}...`);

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

console.log(`\n找到 ${calls.size} 个唯一调用\n`);

const table = {};
const errors = [];

for (const [ck, {idx, key}] of calls) {
    const arrIdx = idx - BASE;
    if (arrIdx < 0 || arrIdx >= stringArray.length) {
        table[ck] = `[RANGE:${arrIdx}/${stringArray.length}]`;
        errors.push(ck);
        continue;
    }
    try {
        const decrypted = _0x2f06da(stringArray[arrIdx], key);
        table[ck] = decrypted;
    } catch(e) {
        table[ck] = `[ERR:${e.message}]`;
        errors.push(ck);
    }
}

// ======== 输出 ========
console.log('========== 解密结果 ==========');
const sorted = [...Object.entries(table)].sort((a, b) => parseInt(a[0]) - parseInt(b[0]));
let successCount = 0;
for (const [ck, val] of sorted) {
    const [idx, key] = ck.split('|');
    const hex = '0x' + parseInt(idx).toString(16).padStart(3);
    const isGood = !val.startsWith('[');
    if (isGood) successCount++;
    console.log(`${hex} | ${key.padEnd(6)} => ${val}`);
}

console.log(`\n成功: ${successCount}/${sorted.length}, 错误: ${errors.length}`);

// 保存
let out = '';
for (const [ck, val] of sorted) out += `${ck} => ${val}\n`;
fs.writeFileSync('c:/tool/RPS市场分析系统/kpl_string_table.txt', out, 'utf-8');
console.log('完成!');
