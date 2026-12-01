import sqlite3
import os
from pathlib import Path

def test_disposable_backup_and_restore():
    db_file = Path("disposable_test.sqlite3")
    backup_file = Path("disposable_backup.sqlite3")
    restored_file = Path("disposable_restored.sqlite3")

    for f in [db_file, backup_file, restored_file]:
        if f.exists():
            f.unlink()

    print("Step 1: Creating disposable test database...")
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    cur.execute("CREATE TABLE students (id INTEGER PRIMARY KEY, name TEXT, enrollment TEXT, marks REAL)")
    cur.execute("INSERT INTO students (name, enrollment, marks) VALUES ('Test Student 1', 'ENR001', 94.5)")
    cur.execute("INSERT INTO students (name, enrollment, marks) VALUES ('Test Student 2', 'ENR002', 88.0)")
    conn.commit()

    # Step 2: Backup
    print("Step 2: Executing database backup via SQLite online backup API...")
    backup_conn = sqlite3.connect(backup_file)
    conn.backup(backup_conn)
    backup_conn.close()
    conn.close()

    assert backup_file.exists(), "Backup file was not created!"
    print(f"Verified backup file created ({backup_file.stat().st_size} bytes).")

    # Step 3: Test Disaster Recovery / Restore
    print("Step 3: Simulating disaster and executing restore to disposable target...")
    restore_conn = sqlite3.connect(restored_file)
    backup_read_conn = sqlite3.connect(backup_file)
    backup_read_conn.backup(restore_conn)
    backup_read_conn.close()

    # Step 4: Verify restored records
    cur_restored = restore_conn.cursor()
    cur_restored.execute("SELECT id, name, enrollment, marks FROM students ORDER BY id")
    rows = cur_restored.fetchall()
    restore_conn.close()

    assert len(rows) == 2, f"Expected 2 rows, got {len(rows)}"
    assert rows[0][1] == 'Test Student 1' and rows[0][3] == 94.5
    assert rows[1][1] == 'Test Student 2' and rows[1][3] == 88.0
    print("Step 4: Restored data verified with 100% data integrity!")

    # Cleanup
    for f in [db_file, backup_file, restored_file]:
        if f.exists():
            f.unlink()
    print("Step 5: Disposable test files cleaned up successfully.")
    return True

if __name__ == '__main__':
    test_disposable_backup_and_restore()
