// QEMU only. Match the 32-bit Android 5.1.1 String16 and libpac C++ ABI.
namespace android {
class String16 {
public:
    explicit String16(const char*);
    String16(const String16&);
    ~String16();
    const unsigned short* data;
};
}

namespace net {
class ProxyErrorListener {
public:
    virtual ~ProxyErrorListener() = default;
    virtual void AlertMessage(android::String16) { failed = true; }
    virtual void ErrorMessage(android::String16) { failed = true; }
    bool failed = false;
};
class ProxyResolverJSBindings {
public:
    static ProxyResolverJSBindings* CreateDefault();
};
class ProxyResolverV8 {
public:
    ProxyResolverV8(ProxyResolverJSBindings*, ProxyErrorListener*);
    virtual ~ProxyResolverV8();
    virtual int GetProxyForURL(android::String16, android::String16, android::String16*);
    virtual void PurgeMemory();
    virtual int SetPacScript(const android::String16&);
private:
    void* context;
    ProxyResolverJSBindings* bindings;
    ProxyErrorListener* listener;
};
}

using android::String16;
static_assert(sizeof(String16) == 4 && sizeof(net::ProxyResolverV8) == 16);
extern bool IsStringASCII(const String16&);

static bool resolve(net::ProxyResolverV8& resolver, const char* host, const char* expected) {
    String16 result("");
    if (resolver.GetProxyForURL(String16("https://tablet.invalid/"), String16(host), &result))
        return false;
    auto text = result.data;
    while (*expected)
        if (*text++ != *expected++) return false;
    return !*text;
}

extern "C" int pac_ready() {
    if (!IsStringASCII(String16("tablet")) || IsStringASCII(String16("caf\xc3\xa9")))
        return 0;
    auto bindings = net::ProxyResolverJSBindings::CreateDefault();
    if (!bindings) return 0;
    net::ProxyErrorListener listener;
    net::ProxyResolverV8 resolver(bindings, &listener);
    String16 script("function FindProxyForURL(url,host){"
                    "return host=='tablet.invalid' ? 'DIRECT' : 'PROXY proxy.invalid:8080';}");
    if (resolver.SetPacScript(script)) return 0;
    return resolve(resolver, "tablet.invalid", "DIRECT") &&
           resolve(resolver, "other.invalid", "PROXY proxy.invalid:8080") && !listener.failed;
}
