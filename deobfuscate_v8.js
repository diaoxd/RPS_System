// v8: 直接复制原始解码函数，不自己重写
const fs = require('fs');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

// ===== Step 1: 提取并执行 _0x1c80 获取字符串数组 =====
const pos1c80 = script.indexOf('function _0x1c80(){');
let depth = 0;
const funcStart = pos1c80 + 'function _0x1c80(){'.length - 1;
let funcEnd = -1;
for (let i = funcStart; i < script.length; i++) {
    if (script[i] === '{') depth++;
    else if (script[i] === '}') {
        depth--;
        if (depth === 0) { funcEnd = i + 1; break; }
    }
}
const func1c80 = script.substring(pos1c80, funcEnd);

// 执行获取数组
const getArray = new Function('_0xod7', func1c80 + '; return _0x1c80();');
const arr = getArray('jsjiami.com.v7');
console.log(`数组长度: ${arr.length}`);

// ===== Step 2: 提取并执行 _0x3883 函数 (含原始base64和RC4) =====
const pos3883 = script.indexOf('function _0x3883(');
depth = 0;
const funcStart3883 = pos3883 + 'function _0x3883('.length;
let funcEnd3883 = -1;
// 找到 'function _0x3883(' 后的第一个 '{'
let bracePos = script.indexOf('{', pos3883);
for (let i = bracePos; i < script.length; i++) {
    if (script[i] === '{') depth++;
    else if (script[i] === '}') {
        depth--;
        if (depth === 0) { funcEnd3883 = i + 1; break; }
    }
}
// 函数在pos3883到funcEnd3883之间，但函数体包含 _0x1c80 的引用
// 让我们直接复制并运行

// 但从之前的经验看，_0x3883 内部调用了 _0x1c80()
// 我们需要确保 _0x1c80 在作用域内

// 方法: 把 _0x1c80 和 _0x3883 一起放到Function中
const combinedCode = func1c80 + ';\n' + script.substring(pos3883, funcEnd3883) + ';\nreturn {arr: _0x1c80(), decode: _0x3883};';

try {
    const factory = new Function('_0xod7', combinedCode);
    const result = factory('jsjiami.com.v7');
    console.log('函数工厂创建成功');
    console.log(`数组: ${result.arr.length} 个元素`);

    // ===== Step 3: 收集所有调用并解码 =====
    const BASE = 0x1e5;
    const callRegex = /(_0x\w+)\(0x([0-9a-fA-F]+)\s*,\s*'([^']*)'\)/g;
    const unique = new Map();
    let cm;
    while ((cm = callRegex.exec(script)) !== null) {
        const idx = parseInt(cm[2], 16);
        const key = cm[3];
        const ck = `${idx}|${key}`;
        if (!unique.has(ck)) unique.set(ck, {idx, key});
    }

    console.log(`${unique.size} 个唯一调用\n`);

    const table = {};
    let ok = 0, bad = 0;
    const decodeFn = result.decode;

    for (const [ck, {idx, key}] of unique) {
        try {
            const val = decodeFn(idx, key);
            table[ck] = val;
            ok++;
        } catch(e) {
            table[ck] = `[ERR:${e.message}]`;
            bad++;
        }
    }

    console.log(`成功: ${ok}, 失败: ${bad}\n`);

    // 输出
    console.log('========== 所有解密结果 ==========');
    const sorted = Object.entries(table).sort((a, b) => parseInt(a[0]) - parseInt(b[0]));
    for (const [ck, val] of sorted) {
        const idx = parseInt(ck.split('|')[0]);
        const key = ck.split('|')[1];
        console.log(`0x${idx.toString(16).padStart(3)} | ${key.padEnd(6)} => ${val}`);
    }

    // 关键URL/API
    console.log('\n========== 关键URL/API ==========');
    for (const [ck, val] of sorted) {
        if (!val.startsWith('[')) {
            const lower = val.toLowerCase();
            if (['http', 'api', 'kpl', 'stock', 'plate', 'sector', 'tdx', '.com', '.cn', '/', 'fetch', 'json', 'data-', 'code', 'web', 'call', 'kapan', 'url', 'href', 'location',
                 'getelement', 'queryselector', 'inner', 'addeventlistener', 'insert', 'dataset', 'classlist', 'textcontent', 'onclick', 'body', 'head'
                ].some(k => lower.includes(k))) {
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
    console.log(`错误: ${e.message}`);
    console.log(e.stack.substring(0, 800));
}
