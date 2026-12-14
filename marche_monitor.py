import requests
import json
import os
import re
from datetime import datetime, timedelta
import time

# --- 設定 ---
LINE_TOKEN = os.getenv('LINE_ACCESS_TOKEN')
DB_FILE = "chum_last_inventory.json"

TARGET_CREATORS = [
    {"name": "宮原梓", "id": "dst_miyaharaazu", "emoji": "🤍", "nickname": "ずに|あずさ|梓|あずにゃん|あずにゃ|みゃずさ|みやはら"},
    {"name": "江本夏渚", "id": "dst_emotonana", "emoji": "❤️", "nickname": "えもと|なな|ななちゃん|えもなな|エモ\(となな\)|江本|エモ"},
    {"name": "柏葉れん", "id": "dst_kashiwabare", "emoji": "🩵", "nickname": "れん|れんちゃん|かし|カシ|ドム|ジオング|かしわば"},
    {"name": "瀬﨑くるみ", "id": "dst_sezakikurum", "emoji": "🩷", "nickname": "陶芸家|くるみん|せざき|せざくる|セザクル"},
    {"name": "詩之宮かこ", "id": "chum_shinomiyak", "emoji": "💛", "nickname": "かこちゃん|かこちま|ちま|かこち|しのみや"},
    {"name": "ChumToto", "id": "chumtoto", "emoji": "🍭", "nickname": "公式|チャムトト"},
]

def convert_to_jst_full(utc_str):
    if not utc_str: return "0000-00-00 00:00"
    try:
        dt_utc = datetime.fromisoformat(utc_str.replace('Z', '+00:00'))
        dt_jst = dt_utc + timedelta(hours=9)
        return dt_jst.strftime("%Y-%m-%d %H:%M")
    except:
        return "0000-00-00 00:00"

def parse_jst(jst_str):
    """convert_to_jst_full の出力 "YYYY-MM-DD HH:MM" を datetime に戻す。解析できなければ None。"""
    try:
        return datetime.strptime(jst_str, "%Y-%m-%d %H:%M")
    except:
        return None

def send_line(message):
    if not LINE_TOKEN:
        print("Error: LINE_ACCESS_TOKEN is not set.")
        return
    url = "https://api.line.me/v2/bot/message/broadcast"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {LINE_TOKEN}"}
    payload = {"messages": [{"type": "text", "text": message}]}
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=15)
        res.raise_for_status()
    except Exception as e:
        print(f"LINE送信エラー: {e}")

def main():
    last_data = {}
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            try: last_data = json.load(f)
            except: last_data = {}

    current_all_data = last_data.copy()
    update_list = []  # 新着・復活した商品を溜めるリスト
    remind_list = []  # 販売開始5分前の商品を溜めるリスト
    now_jst = datetime.utcnow() + timedelta(hours=9)

    for creator in TARGET_CREATORS:
        c_name, c_id, c_emoji = creator["name"], creator["id"], creator["emoji"]
        offset = 0
        while True:
            list_api = f"https://api.marche-yell.com/api/public/products?creator_marche_id={c_id}&limit=100&offset={offset}"
            headers = {"User-Agent": "Mozilla/5.0"}
            try:
                res = requests.get(list_api, headers=headers, timeout=15)
                products = res.json().get('products', [])
                if not products: break
                
                for p in products:
                    p_id = str(p.get('id'))
                    title = p.get('title', '不明')
                    start_jst = convert_to_jst_full(p.get('sales_start_at'))
                    limit = p.get('limit_quantity', 0)
                    stock = limit - p.get('sold_quantity', 0)
                    db_key = f"{c_id}_{p_id}"
                    
                    # 検知ロジック
                    status_prefix = ""
                    if db_key not in last_data:
                        status_prefix = "🍭【新着】"
                    elif stock > 0 and last_data[db_key].get('stock', 0) == 0:
                        status_prefix = "🔄【復活】"
                    
                    if status_prefix:
                        update_list.append({
                            "msg": f"{status_prefix}{c_emoji}{c_name}\n📝 {title}\n📅 開始: {start_jst}\n📦 在庫: {stock}/{limit}\n🔗 https://marche-yell.com/{c_id}/products/{p_id}",
                            "start": start_jst # ソート用
                        })

                    # --- 販売開始5分前リマインド ---
                    # 検知時に販売日時をDBへメモリ済み(start)。開始まで5分以内の商品を拾う。
                    # 開始時刻が変わったら通知済みフラグをリセットして再通知の対象にする。
                    prev_entry = last_data.get(db_key, {})
                    remind_sent = prev_entry.get("remind_sent", False)
                    if prev_entry.get("start") != start_jst:
                        remind_sent = False
                    start_dt = parse_jst(start_jst)
                    if start_dt and not remind_sent:
                        delta_sec = (start_dt - now_jst).total_seconds()
                        if 0 < delta_sec <= 300:
                            mins = int(-(-delta_sec // 60))  # 切り上げ
                            remind_list.append({
                                "db_key": db_key,
                                "msg": f"⏰【まもなく販売開始】{c_emoji}{c_name}\n📝 {title}\n📅 開始: {start_jst}（あと約{mins}分）\n📦 在庫: {stock}/{limit}\n🔗 https://marche-yell.com/{c_id}/products/{p_id}",
                                "start": start_jst # ソート用
                            })

                    current_all_data[db_key] = {"name": c_name, "title": title, "stock": stock, "limit": limit, "start": start_jst, "creator_id": c_id, "remind_sent": remind_sent}
                
                if len(products) < 100: break
                offset += 100
                time.sleep(1)
            except Exception as e:
                print(f"Error ({c_name}): {e}")
                break

    # --- ソートと送信 ---
    if update_list:
        # 販売開始日(start)で降順ソート（新しい順）
        update_list.sort(key=lambda x: x['start'], reverse=True)
        
        # 最新10件を抽出して結合
        top_10 = update_list[:10]
        final_msg = "🌟 ChumToto マルシェ更新情報 🌟\n\n" + "\n\n---\n\n".join([item['msg'] for item in top_10])
        
        send_line(final_msg)

    # --- 販売開始5分前リマインドの送信 ---
    if remind_list:
        # 販売開始が近い順にソート
        remind_list.sort(key=lambda x: x['start'])
        top_10 = remind_list[:10]
        remind_msg = "⏰ ChumToto マルシェ 販売開始まもなく ⏰\n\n" + "\n\n---\n\n".join([item['msg'] for item in top_10])
        send_line(remind_msg)
        # 通知済みを記録して次回以降の重複送信を防ぐ
        for item in top_10:
            if item['db_key'] in current_all_data:
                current_all_data[item['db_key']]["remind_sent"] = True

    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(current_all_data, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
