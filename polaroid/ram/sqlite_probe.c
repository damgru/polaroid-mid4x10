// QEMU only. Leave a committed WAL on the first boot and recover it on the next.
#include <errno.h>
#include <fcntl.h>
#include <sqlite3.h>
#include <string.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <unistd.h>

#define DB "/data/local/tmp/mid4x10.db"
#define CHECK(x) do { if (!(x)) _exit(__LINE__); } while (0)

static void query(sqlite3 *db, const char *sql, const char *expected)
{
    sqlite3_stmt *stmt = NULL;
    CHECK(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(stmt) == SQLITE_ROW);
    const unsigned char *text = sqlite3_column_text(stmt, 0);
    CHECK(text && !strcmp((const char *)text, expected));
    CHECK(sqlite3_step(stmt) == SQLITE_DONE);
    CHECK(sqlite3_finalize(stmt) == SQLITE_OK);
}

static int exec_sql(sqlite3 *db, const char *sql)
{
    return sqlite3_exec(db, sql, NULL, NULL, NULL);
}

void _start(void)
{
    CHECK(getuid() == 2000);
    int signal[2];
    CHECK(!pipe(signal));
    // Fork before any SQLite calls. The competing writer must have its own locks.
    pid_t pid = fork();
    CHECK(pid >= 0);
    sqlite3 *db = NULL;
    if (!pid) {
        char token;
        close(signal[1]);
        CHECK(read(signal[0], &token, 1) == 1 && token == 'W');
        CHECK(sqlite3_open_v2(DB, &db, SQLITE_OPEN_READWRITE, NULL) == SQLITE_OK);
        query(db, "SELECT value FROM sample", "41");
        CHECK(exec_sql(db, "BEGIN IMMEDIATE") == SQLITE_BUSY);
        CHECK(sqlite3_close(db) == SQLITE_OK);
        _exit(0);
    }

    close(signal[0]);
    int again = access(DB, F_OK) == 0;
    CHECK(sqlite3_open_v2(DB, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, NULL) == SQLITE_OK);
    if (again) {
        CHECK(!access(DB "-wal", F_OK));
        query(db, "PRAGMA journal_mode", "wal");
        query(db, "PRAGMA integrity_check", "ok");
        query(db, "SELECT value FROM sample", "42");
        CHECK(exec_sql(db, "DELETE FROM sample") == SQLITE_OK);
    } else {
        query(db, "PRAGMA journal_mode=WAL", "wal");
        CHECK(exec_sql(db, "CREATE TABLE sample(value INTEGER NOT NULL)") == SQLITE_OK);
    }
    CHECK(exec_sql(db, "PRAGMA synchronous=FULL; INSERT INTO sample VALUES(41);"
                       "BEGIN IMMEDIATE; UPDATE sample SET value=42") == SQLITE_OK);
    CHECK(write(signal[1], "W", 1) == 1);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    CHECK(exec_sql(db, "COMMIT") == SQLITE_OK);
    query(db, "SELECT value FROM sample", "42");

    // ART profile locking uses flock, independently of SQLite's fcntl locks.
    int first = open(DB ".lock", O_RDWR | O_CREAT, 0600);
    int second = open(DB ".lock", O_RDWR);
    CHECK(first >= 0 && second >= 0);
    CHECK(!flock(first, LOCK_EX | LOCK_NB));
    CHECK(flock(second, LOCK_EX | LOCK_NB) < 0 && errno == EWOULDBLOCK);
    CHECK(!close(first) && !flock(second, LOCK_EX | LOCK_NB));
    CHECK(!close(second));
    if (again) {
        CHECK(exec_sql(db, "UPDATE sample SET value=43") == SQLITE_OK);
        CHECK(sqlite3_wal_checkpoint_v2(db, NULL, SQLITE_CHECKPOINT_TRUNCATE, NULL, NULL) == SQLITE_OK);
        CHECK(sqlite3_close(db) == SQLITE_OK);
    }
    _exit(0);
}
