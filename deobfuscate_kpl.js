// 反混淆脚本 - 处理 jsjiami.com.v7 混淆的开盘啦HTML
const fs = require('fs');

// 读取原始HTML
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);

// 提取 <script> 标签中的JS代码
const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) {
  console.log('未找到script标签');
  process.exit(1);
}

const obfuscatedJS = scriptMatch[1];

// 在沙箱中运行混淆代码，拦截所有 _0x3883 调用
// 构建字符串映射表
const stringTable = {};

// 先执行代码获取字符串数组
eval(obfuscatedJS);

// 现在 _0x3883 函数已经在全局作用域中定义了
// 遍历所有可能的索引来解密字符串
// 索引范围：从 0x1e5 (485) 开始
const baseOffset = 0x1e5;

// 收集代码中所有使用的索引和密钥对
const calls = [];
const regex = /(_0x\w+)\(0x([0-9a-fA-F]+)\s*,\s*'([^']*)'\)/g;
let match;
while ((match = regex.exec(obfuscatedJS)) !== null) {
  const index = parseInt(match[2], 16);
  const key = match[3];
  const key_id = index + '|' + key;
  if (!calls.some(c => c[0] === index && c[1] === key)) {
    calls.push([index, key]);
  }
}

console.log(`找到 ${calls.length} 个唯一的字符串引用`);
console.log('解密中...\n');

// 解密每个字符串
const decrypted = {};
for (const [index, key] of calls) {
  try {
    const result = _0x3883(index, key);
    decrypted[index + '|' + key] = result;
    console.log(`0x${index.toString(16)} | ${key.padEnd(6)} => "${result}"`);
  } catch (e) {
    console.log(`0x${index.toString(16)} | ${key.padEnd(6)} => ERROR: ${e.message}`);
  }
}

// 现在反混淆整个代码
let deobfuscated = obfuscatedJS;

// 替换所有 _0x3883 / _0x491d01 / _0x22138e 等调用
// 这些变量名都是 _0x3883 的别名
const aliasRegex = /(_0x\w+)\(0x([0-9a-fA-F]+)\s*,\s*'([^']*)'\)/g;
deobfuscated = deobfuscated.replace(aliasRegex, (fullMatch, funcName, indexHex, key) => {
  const lookupKey = parseInt(indexHex, 16) + '|' + key;
  const decoded = decrypted[lookupKey];
  if (decoded !== undefined) {
    return JSON.stringify(decoded);
  }
  return fullMatch; // 保留未解密的
});

// 同时替换变量赋值，如 const _0x491d01=_0x3883
// 移除 jsjiami 标识
deobfuscated = deobfuscated.replace(/var _0xod7='jsjiami\.com\.v7';/, '// [deobfuscated]');
deobfuscated = deobfuscated.replace(/var version_ = 'jsjiami\.com\.v7';/, '// [deobfuscated]');

// 输出反混淆后的代码
const outputPath = 'c:/tool/RPS市场分析系统/开盘啦_deobfuscated.js';
fs.writeFileSync(outputPath, deobfuscated, 'utf-8');
console.log(`\n反混淆代码已写入: ${outputPath}`);

// 同时输出可读的关键信息
console.log('\n========== 关键API/URL汇总 ==========');
for (const [k, v] of Object.entries(decrypted)) {
  if (v.includes('http') || v.includes('api') || v.includes('//') || v.includes('kpl') || v.includes('kapan') || v.includes('open') || v.includes('stock') || v.includes('plate') || v.includes('sector') || v.includes('tdx') || v.includes('tongdaxin')) {
    console.log(`  [${k.split('|')[0]}] ${v}`);
  }
}
