// 主入口：初始化画布、游戏循环
import { CANVAS_WIDTH, CANVAS_HEIGHT } from './constants.js';
import { STATE } from './constants.js';
import { Game } from './game.js';
import { render } from './renderer.js';
import { UIController } from './ui.js';

class App {
    constructor() {
        this.canvas = document.getElementById('game-canvas');
        this.canvas.width = CANVAS_WIDTH;
        this.canvas.height = CANVAS_HEIGHT;
        this.ctx = this.canvas.getContext('2d');

        this.game = new Game();
        this.ui = new UIController(this.game, () => this.render());

        this.lastTime = 0;
        this.running = true;

        this.render();
        this.loop(0);
    }

    render() {
        render(this.ctx, this.game.getRenderState());
    }

    loop(timestamp) {
        if (!this.running) return;

        // 计算 delta time（秒），上限防止跳帧
        let dt = (timestamp - this.lastTime) / 1000;
        if (this.lastTime === 0) dt = 0.016;
        this.lastTime = timestamp;
        if (dt > 0.1) dt = 0.1;

        // 更新游戏逻辑
        const prevState = this.game.state;
        this.game.update(dt);

        // 状态变化时更新UI
        if (this.game.state !== prevState) {
            this.ui.onGameStateChanged();
        }

        // 飞行、倒地状态或有活跃粒子时持续渲染
        if (this.game.state === STATE.FLYING || this.game.state === STATE.FALLING ||
            this.game.particles.length > 0) {
            this.render();
        }

        requestAnimationFrame((t) => this.loop(t));
    }
}

// 启动
window.addEventListener('DOMContentLoaded', () => {
    new App();
});
