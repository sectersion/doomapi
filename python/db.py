# db.py
import sqlite3

_con = sqlite3.connect("sqlite.db")

def init_db():
    _con.execute("CREATE TABLE IF NOT EXISTS users(name, email, token)")

def add_user(email, username, token):
    _con.execute(
        "INSERT INTO users (name, email, token) VALUES (?, ?, ?)",
        (username, email, token)
    )
    _con.commit()

def authenticate_user(token):
    result = _con.execute(
        "SELECT token FROM users WHERE token=?",
        (token,)
    )
    return result.fetchone() is not None
