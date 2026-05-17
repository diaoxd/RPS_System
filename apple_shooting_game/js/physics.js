// 抛物线物理 & 碰撞检测
import { GRAVITY, APPLE_RADIUS, HEAD_RADIUS, BODY_WIDTH, BODY_TOP_Y, BODY_BOTTOM_Y, HEAD_CENTER_Y, GROUND_Y } from './constants.js';

/** 根据角度(度)和力量(初速度)计算初速度分量 */
export function calcVelocity(angleDeg, power) {
    const rad = angleDeg * Math.PI / 180;
    return {
        vx: power * Math.cos(rad),
        vy: -power * Math.sin(rad)  // 屏幕Y轴向下，所以取负
    };
}

/** 计算箭矢在时刻t的位置（从launchX, launchY出发） */
export function calcPosition(launchX, launchY, vx, vy, t) {
    return {
        x: launchX + vx * t,
        y: launchY + vy * t + 0.5 * GRAVITY * t * t
    };
}

/** 计算箭矢在时刻t的速度方向角（度），用于旋转箭矢绘制 */
export function calcAngle(vx, vy, t) {
    const dx = vx;
    const dy = vy + GRAVITY * t;
    return Math.atan2(dy, dx);
}

/** 生成抛物线轨迹预览点 */
export function generateTrajectory(launchX, launchY, vx, vy, dt, maxT) {
    const points = [];
    for (let t = 0; t <= maxT; t += dt) {
        const pos = calcPosition(launchX, launchY, vx, vy, t);
        if (pos.y > GROUND_Y + 50 || pos.x > 950) break;
        points.push(pos);
    }
    return points;
}

/** 检测箭矢尖端是否命中苹果（圆形碰撞） */
export function checkAppleHit(arrowTipX, arrowTipY, appleCenterX, appleCenterY) {
    const dx = arrowTipX - appleCenterX;
    const dy = arrowTipY - appleCenterY;
    return Math.sqrt(dx * dx + dy * dy) <= APPLE_RADIUS;
}

/** 检测箭矢尖端是否命中人物 */
export function checkPersonHit(arrowTipX, arrowTipY, personX) {
    // 头部圆形碰撞
    const headCx = personX;
    const headCy = HEAD_CENTER_Y;
    const dx = arrowTipX - headCx;
    const dy = arrowTipY - headCy;
    if (Math.sqrt(dx * dx + dy * dy) <= HEAD_RADIUS) {
        return { hit: true, part: 'head' };
    }

    // 身体矩形碰撞
    const halfW = BODY_WIDTH / 2;
    if (arrowTipX >= personX - halfW && arrowTipX <= personX + halfW &&
        arrowTipY >= BODY_TOP_Y && arrowTipY <= BODY_BOTTOM_Y) {
        return { hit: true, part: 'body' };
    }

    return { hit: false, part: null };
}

/** 检测箭矢是否落地或飞出屏幕 */
export function isOutOfBounds(x, y) {
    return y > GROUND_Y || x > 950 || x < -50 || y < -200;
}
