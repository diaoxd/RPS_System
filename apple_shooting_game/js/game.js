// 游戏状态机
import {
    CANVAS_WIDTH, CANVAS_HEIGHT, GROUND_Y,
    ARCHER_X, BOW_X, BOW_Y, TARGET_FEET_Y, HEAD_CENTER_Y,
    APPLE_RADIUS, APPLE_Y_OFFSET, HEAD_RADIUS,
    ANGLE_DEFAULT, POWER_DEFAULT, POWER_MAX, POWER_MIN,
    DISTANCE_DEFAULT, DISTANCE_MIN, DISTANCE_MAX,
    STATE, RESULT, POSE
} from './constants.js';
import {
    calcVelocity, calcPosition, calcAngle,
    generateTrajectory, checkAppleHit, checkPersonHit, isOutOfBounds
} from './physics.js';
import { spawnParticles, updateParticles, ParticleType } from './particles.js';

export class Game {
    constructor() {
        this.archerX = ARCHER_X;
        this.targetX = DISTANCE_DEFAULT;
        this.angleDeg = ANGLE_DEFAULT;
        this.power = POWER_DEFAULT;
        this.maxPower = POWER_MAX;
        this.minPower = POWER_MIN;

        this.state = STATE.AIMING;
        this.resultType = null;
        this.currentShooter = 1; // 1=玩家1射箭, 2=玩家2射箭
        this.round = 1;
        this.personPose = POSE.STANDING;
        this.fallProgress = 0;

        // 箭矢状态
        this.arrowPos = null;
        this.arrowAngle = 0;
        this.vx = 0;
        this.vy = 0;
        this.flightTime = 0;
        this.launchX = BOW_X;
        this.launchY = BOW_Y;

        // 轨迹预览
        this.trajectoryPoints = [];

        // 粒子特效
        this.particles = [];

        // 玩家名称
        this.player1Name = '玩家1';
        this.player2Name = '玩家2';

        // 统计
        this.stats = {
            player1Shots: 0,
            player1Hits: 0,
            player2Shots: 0,
            player2Hits: 0
        };

        this.updateTrajectory();
    }

    /** 更新轨迹预览 */
    updateTrajectory() {
        const vel = calcVelocity(this.angleDeg, this.power);
        this.trajectoryPoints = generateTrajectory(
            this.launchX, this.launchY, vel.vx, vel.vy, 0.05, 3.0
        );
    }

    /** 设置距离 */
    setDistance(dist) {
        this.targetX = this.archerX + dist;
        this.updateTrajectory();
    }

    /** 设置角度 */
    setAngle(deg) {
        this.angleDeg = deg;
        this.updateTrajectory();
    }

    /** 设置力量 */
    setPower(power) {
        this.power = power;
        this.updateTrajectory();
    }

    /** 发射箭矢 */
    shoot() {
        if (this.state !== STATE.AIMING) return;

        const vel = calcVelocity(this.angleDeg, this.power);
        this.vx = vel.vx;
        this.vy = vel.vy;
        this.flightTime = 0;
        this.launchX = BOW_X;
        this.launchY = BOW_Y;
        this.arrowPos = { x: this.launchX, y: this.launchY };
        this.state = STATE.FLYING;

        // 记录射击次数
        if (this.currentShooter === 1) {
            this.stats.player1Shots++;
        } else {
            this.stats.player2Shots++;
        }
    }

    /** 每帧更新 */
    update(dt) {
        // 持续更新粒子
        if (this.particles.length > 0) {
            this.particles = updateParticles(this.particles, dt);
        }

        switch (this.state) {
            case STATE.FLYING:
                this.updateFlying(dt);
                break;
            case STATE.FALLING:
                this.updateFalling(dt);
                break;
            case STATE.SWAPPING:
                // 交换动画（简单处理：直接重置）
                this.finishSwap();
                break;
            case STATE.RESULT:
                // 由外部定时器处理
                break;
        }
    }

    /** 更新飞行中的箭矢 */
    updateFlying(dt) {
        this.flightTime += dt;
        const pos = calcPosition(this.launchX, this.launchY, this.vx, this.vy, this.flightTime);
        this.arrowPos = pos;
        this.arrowAngle = calcAngle(this.vx, this.vy, this.flightTime);

        // 检测碰撞
        const appleCenterX = this.targetX;
        const appleCenterY = HEAD_CENTER_Y - HEAD_RADIUS + APPLE_RADIUS + APPLE_Y_OFFSET;

        // 先检测是否命中苹果
        if (checkAppleHit(pos.x, pos.y, appleCenterX, appleCenterY)) {
            this.resultType = RESULT.HIT_APPLE;
            this.state = STATE.VICTORY;
            this.recordHit();
            this.particles.push(...spawnParticles(ParticleType.APPLE_BURST, appleCenterX, appleCenterY));
            return;
        }

        // 再检测是否命中人物
        const personResult = checkPersonHit(pos.x, pos.y, this.targetX);
        if (personResult.hit) {
            this.resultType = RESULT.HIT_PERSON;
            this.state = STATE.FALLING;
            this.fallProgress = 0;
            this.personPose = POSE.FALLING;
            this.recordHit();
            this.particles.push(...spawnParticles(ParticleType.BLOOD_SPRAY, pos.x, pos.y));
            return;
        }

        // 检测是否出界
        if (isOutOfBounds(pos.x, pos.y)) {
            this.resultType = RESULT.MISS;
            this.state = STATE.RESULT;
            this.arrowPos = null;
            // 泥土飞溅在落地位置
            const groundY = GROUND_Y;
            this.particles.push(...spawnParticles(ParticleType.DIRT_SPLASH, pos.x, Math.min(pos.y, groundY)));
            return;
        }
    }

    /** 更新倒地动画 */
    updateFalling(dt) {
        this.fallProgress += dt;
        if (this.fallProgress >= 1.5) {
            this.personPose = POSE.DEAD;
            this.state = STATE.RESULT;
            this.arrowPos = null;
        }
    }

    /** 记录命中（用于统计） */
    recordHit() {
        if (this.currentShooter === 1) {
            this.stats.player1Hits++;
        } else {
            this.stats.player2Hits++;
        }
    }

    /** 交换角色 */
    swapRoles() {
        this.state = STATE.SWAPPING;
        this.currentShooter = this.currentShooter === 1 ? 2 : 1;
        this.round++;
        this.personPose = POSE.STANDING;
        this.arrowPos = null;
        this.particles = [];
        this.angleDeg = ANGLE_DEFAULT;
        this.power = POWER_DEFAULT;
        this.updateTrajectory();
    }

    /** 完成交换 */
    finishSwap() {
        this.state = STATE.AIMING;
        this.resultType = null;
        this.arrowPos = null;
    }

    /** 继续射击（未命中时） */
    continueShooting() {
        this.state = STATE.AIMING;
        this.resultType = null;
        this.arrowPos = null;
        this.personPose = POSE.STANDING;
        this.particles = [];
        this.updateTrajectory();
    }

    /** 重新开始游戏 */
    restart() {
        this.archerX = ARCHER_X;
        this.targetX = DISTANCE_DEFAULT;
        this.angleDeg = ANGLE_DEFAULT;
        this.power = POWER_DEFAULT;
        this.state = STATE.AIMING;
        this.resultType = null;
        this.currentShooter = 1;
        this.round = 1;
        this.personPose = POSE.STANDING;
        this.fallProgress = 0;
        this.arrowPos = null;
        this.particles = [];
        this.stats = {
            player1Shots: 0,
            player1Hits: 0,
            player2Shots: 0,
            player2Hits: 0
        };
        this.updateTrajectory();
    }

    /** 获取用于渲染的状态快照 */
    getRenderState() {
        return {
            archerX: this.archerX,
            targetX: this.targetX,
            angleDeg: this.angleDeg,
            power: this.power,
            maxPower: this.maxPower,
            state: this.state,
            arrowPos: this.arrowPos,
            arrowAngle: this.arrowAngle,
            currentShooter: this.currentShooter,
            round: this.round,
            resultType: this.resultType,
            personPose: this.personPose,
            trajectoryPoints: this.trajectoryPoints,
            player1Name: this.player1Name,
            player2Name: this.player2Name,
            fallProgress: this.fallProgress,
            stats: this.stats,
            distance: this.targetX - this.archerX,
            particles: this.particles
        };
    }
}
