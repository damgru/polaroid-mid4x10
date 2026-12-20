// Disposable Android 17 guest. Query AIDL V6 without requesting any keys.
typedef struct AServiceManager_NotificationRegistration AServiceManager_NotificationRegistration;
#include <android/binder_manager.h>
#include <android/binder_ibinder.h>
#include <android/binder_parcel.h>
#include <android/binder_status.h>
#include <unistd.h>

// This class is used only to associate the remote service descriptor.
static void *create(void *arg) { return arg; }
static void destroy(void *arg) { (void)arg; }
static binder_status_t reject(AIBinder *binder, transaction_code_t code,
                              const AParcel *in, AParcel *out)
{
    return STATUS_UNKNOWN_TRANSACTION;
}

static AParcel *query(AIBinder *service, transaction_code_t code)
{
    AParcel *in = NULL, *out = NULL;
    AStatus *status = NULL;
    if (AIBinder_prepareTransaction(service, &in) != STATUS_OK)
        _exit(43);
    // getSecurityLevel(TRUSTED_ENVIRONMENT) selects the default service
    // slot in keystore2. The diagnostic HAL itself reports SOFTWARE.
    if (code == FIRST_CALL_TRANSACTION && AParcel_writeInt32(in, 1) != STATUS_OK)
        _exit(44);
    if (AIBinder_transact(service, code, &in, &out, 0) != STATUS_OK ||
        AParcel_readStatusHeader(out, &status) != STATUS_OK || !AStatus_isOk(status))
        _exit(45);
    AStatus_delete(status);
    return out;
}

static void require_v6(AIBinder *service, const char *descriptor)
{
    AIBinder_Class *cls = AIBinder_Class_define(descriptor, create, destroy, reject);
    if (!cls || !AIBinder_associateClass(service, cls))
        _exit(42);
    // Stable AIDL getInterfaceVersion.
    AParcel *reply = query(service, FIRST_CALL_TRANSACTION + 16777214);
    int32_t version = 0;
    if (AParcel_readInt32(reply, &version) != STATUS_OK || version != 6)
        _exit(46);
    AParcel_delete(reply);
}

static AIBinder *remote(const char *name, int error)
{
    AIBinder *service = NULL;
    for (unsigned i = 0; i < 80 && !service; i++) {
        usleep(100000);
        service = AServiceManager_checkService(name);
    }
    if (!service || !AIBinder_isRemote(service) || AIBinder_ping(service) != STATUS_OK)
        _exit(error);
    return service;
}

void _start(void)
{
    alarm(12);
    const char *name = "android.system.keystore2.IKeystoreService/default";
    if (getuid() != 2000 || !AServiceManager_isDeclared(name))
        _exit(40);
    AIBinder *service = remote(name, 41);
    require_v6(service, "android.system.keystore2.IKeystoreService");
    AParcel *reply = query(service, FIRST_CALL_TRANSACTION);
    AIBinder *level = NULL;
    if (AParcel_readStrongBinder(reply, &level) != STATUS_OK || !level ||
        !AIBinder_isRemote(level) || AIBinder_ping(level) != STATUS_OK)
        _exit(47);
    AParcel_delete(reply);
    require_v6(level, "android.system.keystore2.IKeystoreSecurityLevel");
    AIBinder_decStrong(level);
    AIBinder_decStrong(service);
    // keystore2_main.rs registers these five services after IKeystoreService.
    const char *others[] = {
        "android.security.apc", "android.security.authorization", "android.security.maintenance",
        "android.security.metrics", "android.security.legacykeystore",
    };
    for (unsigned i = 0; i < sizeof(others) / sizeof(*others); i++)
        AIBinder_decStrong(remote(others[i], 50 + i));
    _exit(0);
}
