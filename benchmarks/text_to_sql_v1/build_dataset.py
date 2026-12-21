import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DATABASES = {
    "retail": {
        "schema": [
            "CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, name TEXT, city TEXT, joined_on TEXT)",
            "CREATE TABLE products (product_id INTEGER PRIMARY KEY, name TEXT, category TEXT, price REAL)",
            "CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(customer_id), ordered_on TEXT, status TEXT)",
            "CREATE TABLE order_items (order_id INTEGER REFERENCES orders(order_id), product_id INTEGER REFERENCES products(product_id), quantity INTEGER, unit_price REAL)",
        ],
        "rows": [
            ("customers", [(1, "Asha", "Pune", "2023-01-10"), (2, "Ben", "Delhi", "2023-05-20"), (3, "Chen", "Pune", "2024-02-15")]),
            ("products", [(1, "Mug", "Home", 12.0), (2, "Book", "Media", 20.0), (3, "Lamp", "Home", 35.0)]),
            ("orders", [(1, 1, "2024-01-05", "shipped"), (2, 2, "2024-02-10", "cancelled"), (3, 1, "2024-03-12", "shipped"), (4, 3, "2023-12-01", "shipped")]),
            ("order_items", [(1, 1, 2, 12.0), (1, 2, 1, 20.0), (2, 3, 1, 35.0), (3, 3, 2, 35.0), (4, 2, 3, 20.0)]),
        ],
        "questions": [
            ("basic_select", "List the names of all customers", "SELECT name FROM customers"),
            ("filtering", "Which customers live in Pune?", "SELECT name FROM customers WHERE city = 'Pune'"),
            ("sorting", "List products from most expensive to least expensive", "SELECT name, price FROM products ORDER BY price DESC"),
            ("count", "How many orders are there?", "SELECT COUNT(*) FROM orders"),
            ("sum", "What is the total quantity of items ordered?", "SELECT SUM(quantity) FROM order_items"),
            ("average", "What is the average product price?", "SELECT AVG(price) FROM products"),
            ("group_by_having", "Which customers have placed more than one order?", "SELECT customer_id, COUNT(*) FROM orders GROUP BY customer_id HAVING COUNT(*) > 1"),
            ("join", "Show each order with the customer name", "SELECT orders.order_id, customers.name FROM orders JOIN customers ON orders.customer_id = customers.customer_id"),
            ("subquery", "Which products cost more than the average product price?", "SELECT name FROM products WHERE price > (SELECT AVG(price) FROM products)"),
            ("date_analytics", "How much revenue came from shipped orders in 2024?", "SELECT SUM(order_items.quantity * order_items.unit_price) FROM order_items JOIN orders ON order_items.order_id = orders.order_id WHERE orders.status = 'shipped' AND orders.ordered_on >= '2024-01-01' AND orders.ordered_on < '2025-01-01'"),
            ("numeric_comparison", "Which order items have a line total above 30?", "SELECT order_id, product_id FROM order_items WHERE quantity * unit_price > 30"),
            ("complex_analytical", "What revenue did each customer generate, from highest to lowest?", "SELECT customers.name, SUM(order_items.quantity * order_items.unit_price) FROM customers JOIN orders ON customers.customer_id = orders.customer_id JOIN order_items ON orders.order_id = order_items.order_id GROUP BY customers.customer_id, customers.name ORDER BY SUM(order_items.quantity * order_items.unit_price) DESC"),
        ],
    },
    "library": {
        "schema": [
            "CREATE TABLE members (member_id INTEGER PRIMARY KEY, name TEXT, town TEXT, active INTEGER)",
            "CREATE TABLE books (book_id INTEGER PRIMARY KEY, title TEXT, genre TEXT, published_year INTEGER)",
            "CREATE TABLE loans (loan_id INTEGER PRIMARY KEY, member_id INTEGER REFERENCES members(member_id), book_id INTEGER REFERENCES books(book_id), loan_date TEXT, returned INTEGER)",
        ],
        "rows": [
            ("members", [(1, "Ira", "Oak", 1), (2, "Jules", "Pine", 1), (3, "Kavi", "Oak", 0)]),
            ("books", [(1, "Blue River", "fiction", 2018), (2, "Data Atlas", "reference", 2022), (3, "Quiet Garden", "fiction", 2012), (4, "Sky Paths", "travel", 2020)]),
            ("loans", [(1, 1, 1, "2024-01-03", 1), (2, 1, 2, "2024-02-04", 0), (3, 2, 3, "2023-12-12", 1), (4, 3, 4, "2024-03-10", 0)]),
        ],
        "questions": [
            ("basic_select", "Show all book titles", "SELECT title FROM books"),
            ("filtering", "Which members are active?", "SELECT name FROM members WHERE active = 1"),
            ("sorting", "List books from newest publication year to oldest", "SELECT title, published_year FROM books ORDER BY published_year DESC"),
            ("count", "How many books are in the fiction genre?", "SELECT COUNT(*) FROM books WHERE genre = 'fiction'"),
            ("distinct", "Which towns have members?", "SELECT DISTINCT town FROM members"),
            ("minimum", "What is the earliest publication year?", "SELECT MIN(published_year) FROM books"),
            ("group_by_having", "Which members have at least two loans?", "SELECT member_id, COUNT(*) FROM loans GROUP BY member_id HAVING COUNT(*) >= 2"),
            ("join", "List the titles currently not returned", "SELECT books.title FROM books JOIN loans ON books.book_id = loans.book_id WHERE loans.returned = 0"),
            ("subquery", "Which members have borrowed a book published after 2020?", "SELECT name FROM members WHERE member_id IN (SELECT member_id FROM loans JOIN books ON loans.book_id = books.book_id WHERE published_year > 2020)"),
            ("date_analytics", "How many loans started during 2024?", "SELECT COUNT(*) FROM loans WHERE loan_date >= '2024-01-01' AND loan_date < '2025-01-01'"),
            ("numeric_comparison", "Which books were published after 2015?", "SELECT title FROM books WHERE published_year > 2015"),
            ("complex_analytical", "How many distinct genres have been borrowed?", "SELECT COUNT(DISTINCT books.genre) FROM books JOIN loans ON books.book_id = loans.book_id"),
        ],
    },
    "clinic": {
        "schema": [
            "CREATE TABLE patients (patient_id INTEGER PRIMARY KEY, name TEXT, city TEXT, birth_year INTEGER)",
            "CREATE TABLE doctors (doctor_id INTEGER PRIMARY KEY, name TEXT, specialty TEXT)",
            "CREATE TABLE visits (visit_id INTEGER PRIMARY KEY, patient_id INTEGER REFERENCES patients(patient_id), doctor_id INTEGER REFERENCES doctors(doctor_id), visit_date TEXT, fee REAL, outcome TEXT)",
        ],
        "rows": [
            ("patients", [(1, "Mina", "North", 1980), (2, "Omar", "South", 1995), (3, "Pia", "North", 1970)]),
            ("doctors", [(1, "Dr Vale", "cardiology"), (2, "Dr Noor", "pediatrics"), (3, "Dr Lin", "cardiology")]),
            ("visits", [(1, 1, 1, "2024-01-10", 120.0, "followup"), (2, 2, 2, "2024-02-14", 80.0, "resolved"), (3, 1, 3, "2024-03-20", 150.0, "followup"), (4, 3, 1, "2023-11-05", 100.0, "resolved")]),
        ],
        "questions": [
            ("basic_select", "List the patient names", "SELECT name FROM patients"),
            ("filtering", "Which patients were born before 1985?", "SELECT name FROM patients WHERE birth_year < 1985"),
            ("sorting", "Show visits ordered from highest fee to lowest", "SELECT visit_id, fee FROM visits ORDER BY fee DESC"),
            ("count", "How many visits were recorded?", "SELECT COUNT(*) FROM visits"),
            ("average", "What is the average visit fee?", "SELECT AVG(fee) FROM visits"),
            ("maximum", "What is the highest visit fee?", "SELECT MAX(fee) FROM visits"),
            ("group_by_having", "Which doctors handled more than one visit?", "SELECT doctor_id, COUNT(*) FROM visits GROUP BY doctor_id HAVING COUNT(*) > 1"),
            ("join", "Show patient names and their visit dates", "SELECT patients.name, visits.visit_date FROM patients JOIN visits ON patients.patient_id = visits.patient_id"),
            ("subquery", "Which patients paid more than the average visit fee?", "SELECT DISTINCT patients.name FROM patients JOIN visits ON patients.patient_id = visits.patient_id WHERE visits.fee > (SELECT AVG(fee) FROM visits)"),
            ("date_analytics", "What fees were charged in the first quarter of 2024?", "SELECT SUM(fee) FROM visits WHERE visit_date >= '2024-01-01' AND visit_date < '2024-04-01'"),
            ("numeric_comparison", "Which visits cost at least 100?", "SELECT visit_id, fee FROM visits WHERE fee >= 100"),
            ("complex_analytical", "What is the total fee for each medical specialty?", "SELECT doctors.specialty, SUM(visits.fee) FROM doctors JOIN visits ON doctors.doctor_id = visits.doctor_id GROUP BY doctors.specialty"),
        ],
    },
    "transit": {
        "schema": [
            "CREATE TABLE routes (route_id INTEGER PRIMARY KEY, route_name TEXT, zone TEXT, distance_km REAL)",
            "CREATE TABLE riders (rider_id INTEGER PRIMARY KEY, name TEXT, home_zone TEXT)",
            "CREATE TABLE trips (trip_id INTEGER PRIMARY KEY, route_id INTEGER REFERENCES routes(route_id), rider_id INTEGER REFERENCES riders(rider_id), trip_date TEXT, fare REAL)",
        ],
        "rows": [
            ("routes", [(1, "Harbor", "A", 12.5), (2, "Hill", "B", 8.0), (3, "Airport", "A", 25.0)]),
            ("riders", [(1, "Rae", "A"), (2, "Sol", "B"), (3, "Tao", "A")]),
            ("trips", [(1, 1, 1, "2024-01-02", 2.5), (2, 2, 2, "2024-01-03", 1.8), (3, 3, 1, "2024-02-20", 5.0), (4, 1, 3, "2023-12-15", 2.5), (5, 3, 2, "2024-03-12", 5.0)]),
        ],
        "questions": [
            ("basic_select", "List every route name", "SELECT route_name FROM routes"),
            ("filtering", "Which routes are in zone A?", "SELECT route_name FROM routes WHERE zone = 'A'"),
            ("sorting", "Order routes by distance from longest to shortest", "SELECT route_name, distance_km FROM routes ORDER BY distance_km DESC"),
            ("count", "How many trips were taken?", "SELECT COUNT(*) FROM trips"),
            ("sum", "What is the total fare collected?", "SELECT SUM(fare) FROM trips"),
            ("average", "What is the average route distance?", "SELECT AVG(distance_km) FROM routes"),
            ("group_by_having", "Which routes had more than one trip?", "SELECT route_id, COUNT(*) FROM trips GROUP BY route_id HAVING COUNT(*) > 1"),
            ("join", "Show route names with the fares paid for each trip", "SELECT routes.route_name, trips.fare FROM routes JOIN trips ON routes.route_id = trips.route_id"),
            ("subquery", "Which riders took a trip costing more than the average fare?", "SELECT DISTINCT riders.name FROM riders JOIN trips ON riders.rider_id = trips.rider_id WHERE trips.fare > (SELECT AVG(fare) FROM trips)"),
            ("date_analytics", "How much fare was collected in 2024?", "SELECT SUM(fare) FROM trips WHERE trip_date >= '2024-01-01' AND trip_date < '2025-01-01'"),
            ("numeric_comparison", "Which trips had a fare of at least five?", "SELECT trip_id, fare FROM trips WHERE fare >= 5"),
            ("complex_analytical", "What total fare did each rider pay?", "SELECT riders.name, SUM(trips.fare) FROM riders JOIN trips ON riders.rider_id = trips.rider_id GROUP BY riders.rider_id, riders.name"),
        ],
    },
    "subscriptions": {
        "schema": [
            "CREATE TABLE subscribers (subscriber_id INTEGER PRIMARY KEY, name TEXT, region TEXT, joined_on TEXT)",
            "CREATE TABLE plans (plan_id INTEGER PRIMARY KEY, plan_name TEXT, monthly_fee REAL, tier TEXT)",
            "CREATE TABLE subscriptions (subscription_id INTEGER PRIMARY KEY, subscriber_id INTEGER REFERENCES subscribers(subscriber_id), plan_id INTEGER REFERENCES plans(plan_id), started_on TEXT, ended_on TEXT)",
            "CREATE TABLE payments (payment_id INTEGER PRIMARY KEY, subscription_id INTEGER REFERENCES subscriptions(subscription_id), paid_on TEXT, amount REAL, status TEXT)",
        ],
        "rows": [
            ("subscribers", [(1, "Uma", "West", "2023-02-01"), (2, "Vic", "East", "2023-07-11"), (3, "Wei", "West", "2024-01-09")]),
            ("plans", [(1, "Basic", 9.0, "entry"), (2, "Plus", 15.0, "standard"), (3, "Pro", 25.0, "premium")]),
            ("subscriptions", [(1, 1, 1, "2024-01-01", None), (2, 2, 2, "2024-02-01", "2024-05-01"), (3, 3, 3, "2024-03-15", None), (4, 1, 2, "2023-01-01", "2023-12-01")]),
            ("payments", [(1, 1, "2024-01-05", 9.0, "paid"), (2, 2, "2024-02-05", 15.0, "paid"), (3, 2, "2024-03-05", 15.0, "failed"), (4, 3, "2024-04-05", 25.0, "paid"), (5, 4, "2023-11-05", 15.0, "paid")]),
        ],
        "questions": [
            ("basic_select", "Show the names of all subscribers", "SELECT name FROM subscribers"),
            ("filtering", "Which subscriptions are still active?", "SELECT subscription_id FROM subscriptions WHERE ended_on IS NULL"),
            ("sorting", "List plans by monthly fee from highest to lowest", "SELECT plan_name, monthly_fee FROM plans ORDER BY monthly_fee DESC"),
            ("count", "How many subscribers are in the West region?", "SELECT COUNT(*) FROM subscribers WHERE region = 'West'"),
            ("sum", "What is the sum of successful payment amounts?", "SELECT SUM(amount) FROM payments WHERE status = 'paid'"),
            ("distinct", "Which payment statuses occur?", "SELECT DISTINCT status FROM payments"),
            ("group_by_having", "Which subscriptions have at least two payments?", "SELECT subscription_id, COUNT(*) FROM payments GROUP BY subscription_id HAVING COUNT(*) >= 2"),
            ("join", "Show subscriber names and their plan names", "SELECT subscribers.name, plans.plan_name FROM subscribers JOIN subscriptions ON subscribers.subscriber_id = subscriptions.subscriber_id JOIN plans ON subscriptions.plan_id = plans.plan_id"),
            ("subquery", "Which plans have a monthly fee above the average plan fee?", "SELECT plan_name FROM plans WHERE monthly_fee > (SELECT AVG(monthly_fee) FROM plans)"),
            ("date_analytics", "How many payments were made during 2024?", "SELECT COUNT(*) FROM payments WHERE paid_on >= '2024-01-01' AND paid_on < '2025-01-01'"),
            ("numeric_comparison", "Which payments were greater than ten?", "SELECT payment_id, amount FROM payments WHERE amount > 10"),
            ("complex_analytical", "What successful payment total did each subscriber make?", "SELECT subscribers.name, SUM(payments.amount) FROM subscribers JOIN subscriptions ON subscribers.subscriber_id = subscriptions.subscriber_id JOIN payments ON subscriptions.subscription_id = payments.subscription_id WHERE payments.status = 'paid' GROUP BY subscribers.subscriber_id, subscribers.name"),
        ],
    },
}


def build() -> None:
    database_dir = ROOT / "databases"
    database_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for database, content in DATABASES.items():
        path = database_dir / f"{database}.sqlite"
        path.unlink(missing_ok=True)
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA foreign_keys = ON")
        for statement in content["schema"]:
            connection.execute(statement)
        for table, rows in content["rows"]:
            placeholders = ",".join("?" for _ in rows[0])
            connection.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
        connection.commit()
        connection.close()
        for index, (category, question, gold_sql) in enumerate(content["questions"], start=1):
            records.append({"dataset_version": "1.0.0", "question_id": f"{database}-{index:02d}", "database_id": database, "database": f"databases/{database}.sqlite", "category": category, "question": question, "gold_sql": gold_sql})
    (ROOT / "questions.jsonl").write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


if __name__ == "__main__":
    build()
