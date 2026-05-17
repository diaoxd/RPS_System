"""Flask API 服务 — 射苹果游戏排行榜"""
from flask import Flask, request, jsonify
from flask_cors import CORS
from .config import HOST, PORT, DEBUG
from .models.score import init_db, save_score, get_top_scores, get_stats

app = Flask(__name__)
CORS(app)


@app.route('/api/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok', 'game': 'apple_shooting'})


@app.route('/api/scores', methods=['GET'])
def scores():
    """获取最近战绩"""
    limit = request.args.get('limit', 10, type=int)
    data = get_top_scores(limit)
    return jsonify({'scores': data, 'stats': get_stats()})


@app.route('/api/scores', methods=['POST'])
def submit_score():
    """提交一局分数"""
    body = request.get_json(force=True)
    required = ['player_name', 'target_name', 'result']
    for field in required:
        if field not in body:
            return jsonify({'error': f'缺少字段: {field}'}), 400

    save_score(
        player_name=body['player_name'],
        target_name=body['target_name'],
        result=body['result'],
        shots=body.get('shots', 0),
        distance=body.get('distance', 500),
        angle=body.get('angle', 45),
        power=body.get('power', 550)
    )
    return jsonify({'message': 'ok'}), 201


if __name__ == '__main__':
    init_db()
    app.run(host=HOST, port=PORT, debug=DEBUG)
