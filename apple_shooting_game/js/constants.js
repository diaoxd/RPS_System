// 游戏常量配置
export const CANVAS_WIDTH = 900;
export const CANVAS_HEIGHT = 500;
export const GROUND_Y = 420;

// 弓箭手位置
export const ARCHER_X = 100;
export const ARCHER_FEET_Y = GROUND_Y;
export const BOW_X = 135;
export const BOW_Y = 335;

// 目标人物（苹果人）默认位置
export const TARGET_DEFAULT_X = 600;
export const TARGET_FEET_Y = GROUND_Y;
export const TARGET_HEAD_TOP_Y = 315;

// 苹果
export const APPLE_RADIUS = 14;
export const APPLE_Y_OFFSET = -8; // 相对于头顶

// 人物碰撞盒
export const HEAD_RADIUS = 18;
export const HEAD_CENTER_Y = 335;
export const BODY_WIDTH = 24;
export const BODY_TOP_Y = 352;
export const BODY_BOTTOM_Y = GROUND_Y;

// 距离范围
export const DISTANCE_MIN = 300;
export const DISTANCE_MAX = 750;
export const DISTANCE_DEFAULT = 500;

// 角度范围（度，相对于水平面）
export const ANGLE_MIN = 10;
export const ANGLE_MAX = 80;
export const ANGLE_DEFAULT = 45;

// 力量范围（初始速度 像素/秒）
export const POWER_MIN = 200;
export const POWER_MAX = 900;
export const POWER_DEFAULT = 550;

// 重力加速度 像素/秒²
export const GRAVITY = 600;

// 箭矢
export const ARROW_LENGTH = 40;
export const ARROW_SPEED_SCALE = 0.6; // 动画时间缩放

// 游戏状态
export const STATE = {
    AIMING: 'aiming',
    FLYING: 'flying',
    RESULT: 'result',
    FALLING: 'falling',
    SWAPPING: 'swapping',
    VICTORY: 'victory',
    RESTART: 'restart'
};

// 结果类型
export const RESULT = {
    HIT_APPLE: 'hit_apple',
    HIT_PERSON: 'hit_person',
    MISS: 'miss'
};

// 人物姿态
export const POSE = {
    STANDING: 'standing',
    FALLING: 'falling',
    DEAD: 'dead'
};
