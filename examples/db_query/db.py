from sqlite3 import connect

db = connect(":memory:", check_same_thread=False)
