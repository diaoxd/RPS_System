// 粒子特效系统
import { GRAVITY } from './constants.js';

export const ParticleType = {
    APPLE_BURST: 'apple_burst',
    BLOOD_SPRAY: 'blood_spray',
    DIRT_SPLASH: 'dirt_splash'
};

/** 根据类型生成一批粒子 */
export function spawnParticles(type, x, y) {
    const particles = [];
    switch (type) {
        case ParticleType.APPLE_BURST:
            spawnAppleBurst(particles, x, y);
            break;
        case ParticleType.BLOOD_SPRAY:
            spawnBloodSpray(particles, x, y);
            break;
        case ParticleType.DIRT_SPLASH:
            spawnDirtSplash(particles, x, y);
            break;
    }
    return particles;
}

function spawnAppleBurst(list, x, y) {
    const count = 20;
    for (let i = 0; i < count; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 80 + Math.random() * 220;
        const size = 2 + Math.random() * 5;

        // 苹果碎片颜色：红色果皮、浅黄果肉、绿色叶片
        const colorRand = Math.random();
        let color;
        if (colorRand < 0.55) {
            color = `hsl(${0 + Math.random() * 15}, 80%, ${45 + Math.random() * 20}%)`;
        } else if (colorRand < 0.85) {
            color = `hsl(${40 + Math.random() * 15}, 70%, ${70 + Math.random() * 20}%)`;
        } else {
            color = `hsl(${110 + Math.random() * 30}, 60%, ${35 + Math.random() * 25}%)`;
        }

        list.push({
            x, y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed - 60,
            life: 0.4 + Math.random() * 0.8,
            maxLife: 0.4 + Math.random() * 0.8,
            color,
            size,
            gravity: true,
            type: ParticleType.APPLE_BURST
        });
    }
    // 果汁飞溅小粒子
    for (let i = 0; i < 8; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 30 + Math.random() * 100;
        list.push({
            x, y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed - 40,
            life: 0.2 + Math.random() * 0.4,
            maxLife: 0.2 + Math.random() * 0.4,
            color: `rgba(255, ${200 + Math.random() * 55}, ${100 + Math.random() * 100}, 0.7)`,
            size: 1.5 + Math.random() * 2,
            gravity: true,
            type: ParticleType.APPLE_BURST
        });
    }
}

function spawnBloodSpray(list, x, y) {
    // 主血液喷射
    const count = 30;
    for (let i = 0; i < count; i++) {
        const angle = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI * 0.8;
        const speed = 60 + Math.random() * 250;
        const size = 1.5 + Math.random() * 4;

        list.push({
            x, y,
            vx: Math.cos(angle) * speed * (0.5 + Math.random()),
            vy: Math.sin(angle) * speed,
            life: 0.3 + Math.random() * 0.9,
            maxLife: 0.3 + Math.random() * 0.9,
            color: `hsl(${0 + Math.random() * 10}, 85%, ${30 + Math.random() * 25}%)`,
            size,
            gravity: true,
            type: ParticleType.BLOOD_SPRAY
        });
    }
    // 血雾微粒
    for (let i = 0; i < 15; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 20 + Math.random() * 80;
        list.push({
            x, y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed - 30,
            life: 0.15 + Math.random() * 0.35,
            maxLife: 0.15 + Math.random() * 0.35,
            color: `rgba(180, 20, 20, ${0.3 + Math.random() * 0.4})`,
            size: 2 + Math.random() * 3,
            gravity: false,
            type: ParticleType.BLOOD_SPRAY
        });
    }
}

function spawnDirtSplash(list, x, y) {
    const count = 25;
    for (let i = 0; i < count; i++) {
        const angle = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI * 0.9;
        const speed = 50 + Math.random() * 180;
        const size = 1.5 + Math.random() * 4;

        const r = 90 + Math.random() * 50;
        const g = 55 + Math.random() * 35;
        const b = 25 + Math.random() * 25;

        list.push({
            x, y,
            vx: Math.cos(angle) * speed * (0.3 + Math.random() * 0.7),
            vy: Math.sin(angle) * speed,
            life: 0.25 + Math.random() * 0.6,
            maxLife: 0.25 + Math.random() * 0.6,
            color: `rgb(${r}, ${g}, ${b})`,
            size,
            gravity: true,
            type: ParticleType.DIRT_SPLASH
        });
    }
    // 碎石
    for (let i = 0; i < 8; i++) {
        const angle = -Math.PI / 2 + (Math.random() - 0.5) * Math.PI;
        const speed = 100 + Math.random() * 200;
        list.push({
            x, y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed,
            life: 0.3 + Math.random() * 0.5,
            maxLife: 0.3 + Math.random() * 0.5,
            color: `rgb(${120 + Math.random() * 40}, ${100 + Math.random() * 30}, ${70 + Math.random() * 30})`,
            size: 2.5 + Math.random() * 3.5,
            gravity: true,
            type: ParticleType.DIRT_SPLASH
        });
    }
}

/** 更新所有粒子，返回仍然存活的粒子 */
export function updateParticles(particles, dt) {
    const alive = [];
    for (const p of particles) {
        p.life -= dt;
        if (p.life <= 0) continue;
        if (p.gravity) {
            p.vy += GRAVITY * dt;
        }
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        alive.push(p);
    }
    return alive;
}

/** 渲染所有粒子 */
export function renderParticles(ctx, particles) {
    for (const p of particles) {
        const alpha = Math.max(0, p.life / p.maxLife);
        ctx.save();
        ctx.globalAlpha = alpha;

        if (p.type === ParticleType.BLOOD_SPRAY && p.size < 2.5) {
            // 血雾用模糊圆
            ctx.fillStyle = p.color;
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
            ctx.fill();
        } else {
            // 碎片用小矩形或不规则形状
            ctx.fillStyle = p.color;
            ctx.fillRect(p.x - p.size / 2, p.y - p.size / 2, p.size, p.size * (0.6 + Math.random() * 0.4));
        }

        ctx.restore();
    }
}
