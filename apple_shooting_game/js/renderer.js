// Canvas 绘制模块
import {
    CANVAS_WIDTH, CANVAS_HEIGHT, GROUND_Y,
    ARCHER_X, BOW_X, BOW_Y,
    APPLE_RADIUS, HEAD_RADIUS, BODY_WIDTH,
    HEAD_CENTER_Y, BODY_TOP_Y, BODY_BOTTOM_Y,
    ARROW_LENGTH, POSE
} from './constants.js';
import { renderParticles } from './particles.js';

/** 绘制天空渐变背景 */
function drawSky(ctx) {
    const grad = ctx.createLinearGradient(0, 0, 0, GROUND_Y);
    grad.addColorStop(0, '#87CEEB');
    grad.addColorStop(0.7, '#B0E0E6');
    grad.addColorStop(1, '#E0F0E8');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, CANVAS_WIDTH, GROUND_Y);
}

/** 绘制地面 */
function drawGround(ctx) {
    // 泥土
    ctx.fillStyle = '#8B7355';
    ctx.fillRect(0, GROUND_Y, CANVAS_WIDTH, CANVAS_HEIGHT - GROUND_Y);
    // 草地
    ctx.fillStyle = '#5D8C3E';
    ctx.fillRect(0, GROUND_Y, CANVAS_WIDTH, 12);
    // 草叶
    ctx.strokeStyle = '#4A7A2E';
    ctx.lineWidth = 1;
    for (let i = 0; i < CANVAS_WIDTH; i += 8) {
        const h = 4 + Math.sin(i * 0.3) * 3;
        ctx.beginPath();
        ctx.moveTo(i, GROUND_Y);
        ctx.lineTo(i + 2, GROUND_Y - h);
        ctx.stroke();
    }
}

/** 绘制远处的山 */
function drawMountains(ctx) {
    ctx.fillStyle = '#7BA05B';
    ctx.beginPath();
    ctx.moveTo(0, GROUND_Y);
    ctx.quadraticCurveTo(200, GROUND_Y - 120, 400, GROUND_Y);
    ctx.quadraticCurveTo(600, GROUND_Y - 80, CANVAS_WIDTH, GROUND_Y);
    ctx.fill();

    ctx.fillStyle = '#8DB86C';
    ctx.beginPath();
    ctx.moveTo(0, GROUND_Y);
    ctx.quadraticCurveTo(150, GROUND_Y - 80, 350, GROUND_Y);
    ctx.quadraticCurveTo(550, GROUND_Y - 100, CANVAS_WIDTH, GROUND_Y);
    ctx.fill();
}

/** 绘制云朵 */
function drawClouds(ctx) {
    ctx.fillStyle = 'rgba(255,255,255,0.7)';
    drawCloud(ctx, 150, 50, 30);
    drawCloud(ctx, 500, 70, 25);
    drawCloud(ctx, 750, 40, 20);
}

function drawCloud(ctx, x, y, r) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.arc(x + r * 1.2, y - r * 0.3, r * 0.8, 0, Math.PI * 2);
    ctx.arc(x + r * 2, y, r * 0.9, 0, Math.PI * 2);
    ctx.arc(x + r, y - r * 0.4, r * 0.7, 0, Math.PI * 2);
    ctx.fill();
}

/** 绘制弓箭手 */
function drawArcher(ctx, aiming, angleDeg) {
    const fx = ARCHER_X;
    const fy = GROUND_Y;

    ctx.save();
    ctx.translate(fx, fy);

    // 腿
    ctx.strokeStyle = '#4A3728';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(0, -65);
    ctx.lineTo(-8, -30);
    ctx.lineTo(-10, -2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, -65);
    ctx.lineTo(8, -30);
    ctx.lineTo(10, -2);
    ctx.stroke();

    // 身体
    ctx.strokeStyle = '#3C5A9C';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(0, -80);
    ctx.lineTo(0, -30);
    ctx.stroke();

    // 手臂（持弓手）
    ctx.strokeStyle = '#DEB887';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(0, -72);
    ctx.lineTo(20, -62);
    ctx.stroke();

    // 拉弦手
    if (aiming) {
        ctx.beginPath();
        ctx.moveTo(0, -68);
        ctx.lineTo(0, -55);
        ctx.stroke();
    } else {
        ctx.beginPath();
        ctx.moveTo(0, -68);
        ctx.lineTo(8, -58);
        ctx.stroke();
    }

    // 弓
    ctx.strokeStyle = '#8B4513';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(20, -65, 25, -Math.PI / 2 - 0.6, -Math.PI / 2 + 0.6);
    ctx.stroke();

    // 弓弦
    ctx.strokeStyle = '#CCC';
    ctx.lineWidth = 1;
    ctx.beginPath();
    const bowLeftX = 20 + 25 * Math.cos(-Math.PI / 2 - 0.6);
    const bowLeftY = -65 + 25 * Math.sin(-Math.PI / 2 - 0.6);
    const bowRightX = 20 + 25 * Math.cos(-Math.PI / 2 + 0.6);
    const bowRightY = -65 + 25 * Math.sin(-Math.PI / 2 + 0.6);
    ctx.moveTo(bowLeftX, bowLeftY);
    if (aiming) {
        ctx.lineTo(0, -55);
    } else {
        ctx.lineTo(8, -58);
    }
    ctx.lineTo(bowRightX, bowRightY);
    ctx.stroke();

    // 如果瞄准，绘制箭矢在弓上
    if (aiming) {
        const rad = angleDeg * Math.PI / 180;
        ctx.save();
        ctx.translate(0, -55);
        ctx.rotate(-rad);
        ctx.strokeStyle = '#6B3A1F';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(-ARROW_LENGTH, 0);
        ctx.lineTo(ARROW_LENGTH, 0);
        ctx.stroke();
        // 箭头
        ctx.fillStyle = '#888';
        ctx.beginPath();
        ctx.moveTo(ARROW_LENGTH, 0);
        ctx.lineTo(ARROW_LENGTH - 8, -3);
        ctx.lineTo(ARROW_LENGTH - 8, 3);
        ctx.fill();
        // 箭羽
        ctx.fillStyle = '#E74C3C';
        ctx.beginPath();
        ctx.moveTo(-ARROW_LENGTH, 0);
        ctx.lineTo(-ARROW_LENGTH + 8, -4);
        ctx.lineTo(-ARROW_LENGTH + 6, 0);
        ctx.lineTo(-ARROW_LENGTH + 8, 4);
        ctx.fill();
        ctx.restore();
    }

    // 头
    ctx.fillStyle = '#DEB887';
    ctx.beginPath();
    ctx.arc(0, -85, 14, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#C9A87C';
    ctx.lineWidth = 1;
    ctx.stroke();

    // 帽子
    ctx.fillStyle = '#5C3317';
    ctx.beginPath();
    ctx.ellipse(0, -92, 15, 5, 0, Math.PI, 0);
    ctx.fill();
    ctx.fillRect(-12, -92, 24, 6);

    ctx.restore();
}

/** 绘制苹果人（头顶苹果的人） */
function drawApplePerson(ctx, x, pose) {
    const fx = x;
    const fy = GROUND_Y;

    ctx.save();

    if (pose === POSE.FALLING || pose === POSE.DEAD) {
        // 绘制倒地的人
        ctx.translate(fx + 30, fy - 5);
        ctx.rotate(Math.PI / 3);

        // 腿
        ctx.strokeStyle = '#4A3728';
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(0, -50);
        ctx.lineTo(15, -20);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(0, -50);
        ctx.lineTo(-10, -25);
        ctx.stroke();

        // 身体
        ctx.strokeStyle = '#8B2500';
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(0, -70);
        ctx.lineTo(0, -20);
        ctx.stroke();

        // 手臂
        ctx.strokeStyle = '#DEB887';
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(0, -60);
        ctx.lineTo(20, -35);
        ctx.stroke();

        // 头
        ctx.fillStyle = '#DEB887';
        ctx.beginPath();
        ctx.arc(0, -80, 14, 0, Math.PI * 2);
        ctx.fill();

        // 苹果滚到地上
        ctx.fillStyle = '#E74C3C';
        ctx.beginPath();
        ctx.arc(25, 0, APPLE_RADIUS, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#27AE60';
        ctx.fillRect(28, -6, 6, 2);
        ctx.strokeStyle = '#1E8449';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(28, -4);
        ctx.quadraticCurveTo(30, -10, 32, -4);
        ctx.stroke();

        ctx.restore();
        return;
    }

    ctx.translate(fx, fy);

    // 腿
    ctx.strokeStyle = '#4A3728';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(0, -65);
    ctx.lineTo(-8, -30);
    ctx.lineTo(-10, -2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, -65);
    ctx.lineTo(8, -30);
    ctx.lineTo(10, -2);
    ctx.stroke();

    // 身体
    ctx.strokeStyle = '#8B2500';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(0, -80);
    ctx.lineTo(0, -30);
    ctx.stroke();

    // 手臂
    ctx.strokeStyle = '#DEB887';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(0, -68);
    ctx.lineTo(-15, -50);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, -68);
    ctx.lineTo(15, -55);
    ctx.stroke();

    // 头
    ctx.fillStyle = '#DEB887';
    ctx.beginPath();
    ctx.arc(0, -85, HEAD_RADIUS - 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#C9A87C';
    ctx.lineWidth = 1;
    ctx.stroke();

    // 眼睛
    ctx.fillStyle = '#333';
    ctx.beginPath();
    ctx.arc(-5, -88, 2, 0, Math.PI * 2);
    ctx.arc(5, -88, 2, 0, Math.PI * 2);
    ctx.fill();

    // 嘴（紧张）
    ctx.strokeStyle = '#333';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(0, -80, 5, 0.1, Math.PI - 0.1);
    ctx.stroke();

    // 苹果
    const appleY = -85 - HEAD_RADIUS + 4 - APPLE_RADIUS + 6;
    drawApple(ctx, 0, appleY);

    ctx.restore();
}

/** 绘制苹果 */
function drawApple(ctx, x, y) {
    // 苹果身体
    ctx.fillStyle = '#E74C3C';
    ctx.beginPath();
    ctx.arc(x, y, APPLE_RADIUS, 0, Math.PI * 2);
    ctx.fill();
    // 高光
    ctx.fillStyle = 'rgba(255,255,255,0.3)';
    ctx.beginPath();
    ctx.arc(x - 3, y - 4, APPLE_RADIUS * 0.4, 0, Math.PI * 2);
    ctx.fill();
    // 叶子
    ctx.fillStyle = '#27AE60';
    ctx.beginPath();
    ctx.ellipse(x + 5, y - APPLE_RADIUS + 2, 6, 3, 0.3, 0, Math.PI * 2);
    ctx.fill();
    // 茎
    ctx.strokeStyle = '#5C3317';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x + 2, y - APPLE_RADIUS);
    ctx.quadraticCurveTo(x + 4, y - APPLE_RADIUS - 5, x + 7, y - APPLE_RADIUS - 3);
    ctx.stroke();
}

/** 绘制飞行中的箭矢 */
function drawArrow(ctx, x, y, angle) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(angle);

    // 箭杆
    ctx.strokeStyle = '#6B3A1F';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(-ARROW_LENGTH, 0);
    ctx.lineTo(ARROW_LENGTH, 0);
    ctx.stroke();

    // 箭头
    ctx.fillStyle = '#AAA';
    ctx.beginPath();
    ctx.moveTo(ARROW_LENGTH, 0);
    ctx.lineTo(ARROW_LENGTH - 8, -4);
    ctx.lineTo(ARROW_LENGTH - 8, 4);
    ctx.fill();

    // 箭羽
    ctx.fillStyle = '#E74C3C';
    ctx.beginPath();
    ctx.moveTo(-ARROW_LENGTH, 0);
    ctx.lineTo(-ARROW_LENGTH + 8, -5);
    ctx.lineTo(-ARROW_LENGTH + 5, 0);
    ctx.lineTo(-ARROW_LENGTH + 8, 5);
    ctx.fill();

    ctx.restore();
}

/** 绘制距离标记线 */
function drawDistanceMarkers(ctx, archerX, targetX) {
    const y = GROUND_Y + 30;
    ctx.strokeStyle = '#666';
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(archerX, y);
    ctx.lineTo(targetX, y);
    ctx.stroke();
    ctx.setLineDash([]);

    // 端点
    ctx.fillStyle = '#666';
    ctx.beginPath();
    ctx.arc(archerX, y, 3, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(targetX, y, 3, 0, Math.PI * 2);
    ctx.fill();

    // 距离文字
    const dist = targetX - archerX;
    ctx.fillStyle = '#333';
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(`距离: ${dist}px`, (archerX + targetX) / 2, y + 16);
}

/** 绘制结果提示 */
function drawResultText(ctx, text, color) {
    ctx.save();
    ctx.fillStyle = 'rgba(0,0,0,0.5)';
    ctx.fillRect(CANVAS_WIDTH / 2 - 120, CANVAS_HEIGHT / 2 - 30, 240, 60);
    ctx.fillStyle = color;
    ctx.font = 'bold 28px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, CANVAS_WIDTH / 2, CANVAS_HEIGHT / 2);
    ctx.restore();
}

/** 绘制力量条 */
function drawPowerBar(ctx, power, maxPower) {
    const barX = 20;
    const barY = CANVAS_HEIGHT - 60;
    const barW = 150;
    const barH = 16;
    const ratio = power / maxPower;

    ctx.fillStyle = '#333';
    ctx.fillRect(barX - 2, barY - 2, barW + 4, barH + 4);

    const grad = ctx.createLinearGradient(barX, 0, barX + barW, 0);
    grad.addColorStop(0, '#27AE60');
    grad.addColorStop(0.5, '#F1C40F');
    grad.addColorStop(1, '#E74C3C');
    ctx.fillStyle = grad;
    ctx.fillRect(barX, barY, barW * ratio, barH);

    ctx.fillStyle = '#FFF';
    ctx.font = '11px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(`力量 ${Math.round(ratio * 100)}%`, barX + barW / 2, barY + barH / 2 + 4);
}

/** 绘制角度指示器 */
function drawAngleIndicator(ctx, bowX, bowY, angleDeg) {
    const rad = angleDeg * Math.PI / 180;
    const len = 50;

    ctx.save();
    ctx.strokeStyle = 'rgba(255,255,255,0.5)';
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(bowX, bowY);
    ctx.lineTo(bowX + len, bowY);
    ctx.stroke();

    ctx.strokeStyle = 'rgba(255,200,0,0.6)';
    ctx.setLineDash([]);
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(bowX, bowY);
    ctx.lineTo(bowX + len * Math.cos(-rad), bowY + len * Math.sin(-rad));
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = '#FFC800';
    ctx.font = '12px sans-serif';
    ctx.fillText(`${angleDeg}°`, bowX + 55, bowY - 5);

    ctx.restore();
}

/** 绘制玩家信息 */
function drawPlayerInfo(ctx, player1Name, player2Name, currentShooter, round) {
    ctx.fillStyle = '#FFF';
    ctx.font = 'bold 14px sans-serif';
    ctx.textAlign = 'left';
    const p1Text = `🏹 ${player1Name}`;
    const p2Text = `🍎 ${player2Name}`;
    const isP1 = currentShooter === 1;

    ctx.fillStyle = isP1 ? '#FFD700' : 'rgba(255,255,255,0.7)';
    ctx.fillText(p1Text, 10, 20);
    ctx.fillStyle = isP1 ? 'rgba(255,255,255,0.7)' : '#FFD700';
    ctx.fillText(p2Text, CANVAS_WIDTH - 120, 20);

    ctx.fillStyle = '#FFF';
    ctx.textAlign = 'right';
    ctx.fillText(`第 ${round} 轮`, CANVAS_WIDTH - 10, 20);
}

/** 绘制轨迹预览虚线 */
function drawTrajectoryPreview(ctx, points) {
    if (points.length < 2) return;
    ctx.save();
    ctx.strokeStyle = 'rgba(255,255,255,0.4)';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    ctx.moveTo(points[0].x, points[0].y);
    for (let i = 1; i < points.length; i++) {
        ctx.lineTo(points[i].x, points[i].y);
    }
    ctx.stroke();
    ctx.setLineDash([]);

    // 落点标记
    const last = points[points.length - 1];
    ctx.fillStyle = 'rgba(255,255,255,0.5)';
    ctx.beginPath();
    ctx.arc(last.x, last.y, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
}

/** 主渲染函数 */
export function render(ctx, gameState) {
    ctx.clearRect(0, 0, CANVAS_WIDTH, CANVAS_HEIGHT);

    drawSky(ctx);
    drawClouds(ctx);
    drawMountains(ctx);
    drawGround(ctx);

    const { archerX, targetX, angleDeg, power, maxPower, state,
            arrowPos, arrowAngle, currentShooter, round, resultType,
            personPose, trajectoryPoints, player1Name, player2Name,
            fallProgress, particles } = gameState;

    // 距离标记
    drawDistanceMarkers(ctx, archerX, targetX);

    if (state === 'aiming') {
        drawTrajectoryPreview(ctx, trajectoryPoints);
    }

    // 绘制人物
    const isAiming = state === 'aiming';
    drawArcher(ctx, isAiming, angleDeg);

    // 目标人物
    if (personPose === POSE.FALLING) {
        drawApplePerson(ctx, targetX, POSE.FALLING);
    } else if (personPose === POSE.DEAD) {
        drawApplePerson(ctx, targetX, POSE.DEAD);
    } else {
        drawApplePerson(ctx, targetX, POSE.STANDING);
    }

    // 飞行中的箭
    if (arrowPos && (state === 'flying' || state === 'result' || state === 'victory')) {
        drawArrow(ctx, arrowPos.x, arrowPos.y, arrowAngle);
    }

    // 角度指示
    if (state === 'aiming') {
        drawAngleIndicator(ctx, BOW_X, BOW_Y, angleDeg);
        drawPowerBar(ctx, power, maxPower);
    }

    // 粒子特效
    if (particles && particles.length > 0) {
        renderParticles(ctx, particles);
    }

    // 玩家信息
    drawPlayerInfo(ctx, player1Name, player2Name, currentShooter, round);

    // 结果文字
    if (state === 'result' || state === 'victory') {
        let text, color;
        if (resultType === 'hit_apple') {
            text = '🍎 命中苹果！胜利！';
            color = '#FFD700';
        } else if (resultType === 'hit_person') {
            text = '💀 射中人！交换角色！';
            color = '#E74C3C';
        } else {
            text = '💨 未命中，继续射击';
            color = '#FFF';
        }
        drawResultText(ctx, text, color);
    }
}
