// v7: 完整运行原始混淆脚本，拦截_0x3883输出所有解密值
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);
let scriptContent = html.match(/<script>([\s\S]*?)<\/script>/)[1];

// 创建拦截代理：在脚本末尾添加代码来输出所有解密后的字符串
// 方法: 在 eval 之后，遍历 _0x1c80() 数组中的所有元素
// 因为 IIFE 的 while 循环已经预解码了数组中的元素

// 直接在 vm 沙箱中运行原始脚本
const sandbox = {
    document: {
        getElementById: () => ({
            innerHTML: '', style: {},
            addEventListener: () => {},
            querySelectorAll: () => [],
            insertRow: () => ({dataset:{},cells:[],style:{},classList:{add:()=>{},remove:()=>{}},addEventListener:()=>{},insertCell:()=>({})}),
            getElementsByTagName: () => [],
        }),
        querySelectorAll: () => [],
        addEventListener: () => {},
        body: { appendChild: () => {}, removeChild: () => {} },
        createElement: () => ({ value: '', select: () => {}, style: {} }),
        execCommand: () => {},
    },
    window: { location: { href: '' } },
    navigator: { clipboard: { writeText: () => Promise.resolve() } },
    fetch: () => Promise.resolve({ json: () => Promise.resolve({list:[],count:0}) }),
    console: { error: () => {}, log: () => {} },
    alert: () => {},
    setTimeout: () => {},
    Math: Math,
    parseInt: parseInt,
    parseFloat: parseFloat,
    String: String,
    Array: Array,
    Object: Object,
    decodeURIComponent: decodeURIComponent,
};

const ctx = vm.createContext(sandbox);

try {
    vm.runInContext(scriptContent, ctx);
    console.log('脚本执行成功');

    // 获取字符串数组
    const arr = vm.runInContext('_0x1c80()', ctx);
    console.log(`字符串数组长度: ${arr.length}`);

    // 打印所有元素（前10个和后10个）
    console.log('\n前10个元素:');
    for (let i = 0; i < Math.min(10, arr.length); i++) {
        console.log(`  [${i}] = ${String(arr[i]).substring(0, 80)}`);
    }

    // 同时获取 _0x3883 函数来解码
    // 但是 _0x3883 在沙箱中是私有的...
    // 让我们在沙箱中直接解码

} catch(e) {
    console.log(`执行错误: ${e.message}`);
    console.log(e.stack.substring(0, 500));
}
