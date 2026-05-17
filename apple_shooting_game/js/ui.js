// UI 控件事件绑定
import { ANGLE_MIN, ANGLE_MAX, POWER_MIN, POWER_MAX, DISTANCE_MIN, DISTANCE_MAX } from './constants.js';
import { STATE, RESULT } from './constants.js';

export class UIController {
    constructor(game, onStateChange) {
        this.game = game;
        this.onStateChange = onStateChange;
        this.resultTimer = null;
        this.bindEvents();
        this.updateSliders();
    }

    bindEvents() {
        // 距离滑块
        const distSlider = document.getElementById('dist-slider');
        const distValue = document.getElementById('dist-value');
        distSlider.addEventListener('input', () => {
            const val = parseInt(distSlider.value);
            distValue.textContent = val;
            this.game.setDistance(val);
            this.onStateChange();
        });

        // 角度滑块
        const angleSlider = document.getElementById('angle-slider');
        const angleValue = document.getElementById('angle-value');
        angleSlider.addEventListener('input', () => {
            const val = parseInt(angleSlider.value);
            angleValue.textContent = val;
            this.game.setAngle(val);
            this.onStateChange();
        });

        // 力量滑块
        const powerSlider = document.getElementById('power-slider');
        const powerValue = document.getElementById('power-value');
        powerSlider.addEventListener('input', () => {
            const val = parseInt(powerSlider.value);
            powerValue.textContent = val;
            this.game.setPower(val);
            this.onStateChange();
        });

        // 射击按钮
        document.getElementById('btn-shoot').addEventListener('click', () => {
            this.shoot();
        });

        // 键盘事件
        document.addEventListener('keydown', (e) => {
            switch (e.code) {
                case 'Space':
                    e.preventDefault();
                    if (this.game.state === STATE.AIMING) {
                        this.shoot();
                    }
                    break;
                case 'ArrowUp':
                    e.preventDefault();
                    this.adjustAngle(1);
                    break;
                case 'ArrowDown':
                    e.preventDefault();
                    this.adjustAngle(-1);
                    break;
                case 'ArrowLeft':
                    e.preventDefault();
                    this.adjustPower(-10);
                    break;
                case 'ArrowRight':
                    e.preventDefault();
                    this.adjustPower(10);
                    break;
            }
        });

        // 继续射击 / 交换角色按钮
        document.getElementById('btn-continue').addEventListener('click', () => {
            this.handleContinue();
        });

        // 重新开始按钮
        document.getElementById('btn-restart').addEventListener('click', () => {
            this.game.restart();
            this.updateSliders();
            this.hideResultButtons();
            this.showShootButton();
            this.clearResultTimer();
            this.onStateChange();
        });

        // 玩家名称输入
        document.getElementById('p1-name').addEventListener('input', (e) => {
            this.game.player1Name = e.target.value || '玩家1';
            this.onStateChange();
        });
        document.getElementById('p2-name').addEventListener('input', (e) => {
            this.game.player2Name = e.target.value || '玩家2';
            this.onStateChange();
        });
    }

    adjustAngle(delta) {
        if (this.game.state !== STATE.AIMING) return;
        const newVal = Math.min(ANGLE_MAX, Math.max(ANGLE_MIN, this.game.angleDeg + delta));
        this.game.setAngle(newVal);
        document.getElementById('angle-slider').value = newVal;
        document.getElementById('angle-value').textContent = newVal;
        this.onStateChange();
    }

    adjustPower(delta) {
        if (this.game.state !== STATE.AIMING) return;
        const newVal = Math.min(POWER_MAX, Math.max(POWER_MIN, this.game.power + delta));
        this.game.setPower(newVal);
        document.getElementById('power-slider').value = newVal;
        document.getElementById('power-value').textContent = newVal;
        this.onStateChange();
    }

    shoot() {
        if (this.game.state !== STATE.AIMING) return;
        this.game.shoot();
        this.hideShootButton();
        this.onStateChange();
    }

    handleContinue() {
        this.clearResultTimer();
        if (this.game.resultType === RESULT.HIT_PERSON) {
            this.game.swapRoles();
            this.updateSliders();
        } else {
            this.game.continueShooting();
        }
        this.hideResultButtons();
        this.showShootButton();
        this.disableSliders(false);
        this.onStateChange();
    }

    /** 游戏状态变化时更新 UI */
    onGameStateChanged() {
        const state = this.game.state;
        const resultType = this.game.resultType;

        if (state === STATE.FLYING || state === STATE.FALLING) {
            this.hideShootButton();
            this.hideResultButtons();
            this.disableSliders(true);
        }

        if (state === STATE.VICTORY || state === STATE.RESULT) {
            this.showResultButtons(resultType);
            this.disableSliders(true);
        }

        if (state === STATE.AIMING) {
            this.showShootButton();
            this.hideResultButtons();
            this.disableSliders(false);
        }

        this.updateStats();
        this.onStateChange();
    }

    showResultButtons(resultType) {
        const btnContinue = document.getElementById('btn-continue');
        const btnRestart = document.getElementById('btn-restart');

        btnRestart.style.display = 'inline-block';

        if (resultType === RESULT.HIT_APPLE) {
            btnContinue.style.display = 'none';
        } else if (resultType === RESULT.HIT_PERSON) {
            btnContinue.style.display = 'inline-block';
            btnContinue.textContent = '交换角色，下一轮';
        } else {
            btnContinue.style.display = 'inline-block';
            btnContinue.textContent = '继续射击';
        }
    }

    hideResultButtons() {
        document.getElementById('btn-continue').style.display = 'none';
        document.getElementById('btn-restart').style.display = 'none';
    }

    showShootButton() {
        document.getElementById('btn-shoot').style.display = 'inline-block';
    }

    hideShootButton() {
        document.getElementById('btn-shoot').style.display = 'none';
    }

    disableSliders(disabled) {
        document.getElementById('dist-slider').disabled = disabled;
        document.getElementById('angle-slider').disabled = disabled;
        document.getElementById('power-slider').disabled = disabled;
    }

    updateSliders() {
        document.getElementById('dist-slider').value = this.game.targetX - this.game.archerX;
        document.getElementById('dist-value').textContent = this.game.targetX - this.game.archerX;
        document.getElementById('angle-slider').value = this.game.angleDeg;
        document.getElementById('angle-value').textContent = this.game.angleDeg;
        document.getElementById('power-slider').value = this.game.power;
        document.getElementById('power-value').textContent = this.game.power;
    }

    updateStats() {
        const s = this.game.stats;
        document.getElementById('stat-p1-shots').textContent = s.player1Shots;
        document.getElementById('stat-p1-hits').textContent = s.player1Hits;
        document.getElementById('stat-p2-shots').textContent = s.player2Shots;
        document.getElementById('stat-p2-hits').textContent = s.player2Hits;

        const p1Acc = s.player1Shots > 0 ? Math.round(s.player1Hits / s.player1Shots * 100) : 0;
        const p2Acc = s.player2Shots > 0 ? Math.round(s.player2Hits / s.player2Shots * 100) : 0;
        document.getElementById('stat-p1-acc').textContent = p1Acc + '%';
        document.getElementById('stat-p2-acc').textContent = p2Acc + '%';
    }

    clearResultTimer() {
        if (this.resultTimer) {
            clearTimeout(this.resultTimer);
            this.resultTimer = null;
        }
    }
}
