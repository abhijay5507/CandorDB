
import json
import sqlite3
from pathlib import Path

folder = Path("evaluation_demo")
folder.mkdir(exist_ok=True)

database = folder / "shop.sqlite"

with sqlite3.connect(database) as conn:
    conn.executescript("""
        DROP TABLE IF EXISTS sales;
        DROP TABLE IF EXISTS products;

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT,
            unit_price REAL
        );

        CREATE TABLE sales (
            sale_id INTEGER PRIMARY KEY,
            product_id INTEGER,
            quantity INTEGER
        );

        INSERT INTO products VALUES
        (1, 'Keyboard', 50),
        (2, 'Mouse', 25),
        (3, 'Monitor', 200);

        INSERT INTO sales VALUES
        (1, 1, 10),
        (2, 2, 30),
        (3, 3, 2),
        (4, 1, 4),
        (5, 3, 1);
    """)

record = {
    "question": "Which product generated the highest total sales revenue?",
    "database": "shop.sqlite",
    "gold_sql": """
        SELECT p.product_name,
               SUM(p.unit_price * s.quantity) AS total_revenue
        FROM products p
        JOIN sales s ON p.product_id = s.product_id
        GROUP BY p.product_name
        ORDER BY total_revenue DESC
        LIMIT 1
    """
}

(folder / "questions.jsonl").write_text(
    json.dumps(record) + "\n",
    encoding="utf-8"
)

print("Evaluation dataset created successfully.")
