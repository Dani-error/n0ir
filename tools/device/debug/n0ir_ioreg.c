/* n0ir_ioreg: list IORegistry services by class, for iOS 6 (which ships no ioreg).
 * usage: n0ir_ioreg <class> [-p]     -p also prints each service's properties as XML
 *
 * Build: tools/scripts/build_device.sh */
#include "../common.h"

int main(int argc, char **argv) {
    if (argc < 2) {
        print("usage: n0ir_ioreg <class> [-p]\n");
        return 2;
    }

    dlopen(IOKIT, RTLD_NOW);
    dlopen(COREFOUNDATION, RTLD_NOW);
    FIND(void *, IOServiceMatching, (const char *));
    FIND(int, IOServiceGetMatchingServices, (u32, void *, u32 *));
    FIND(u32, IOIteratorNext, (u32));
    FIND(int, IOObjectGetClass, (u32, char *));
    FIND(int, IORegistryEntryGetName, (u32, char *));
    FIND(int, IORegistryEntryGetPath, (u32, const char *, char *));
    FIND(int, IORegistryEntryCreateCFProperties, (u32, void **, void *, u32));
    FIND(void *, CFPropertyListCreateXMLData, (void *, void *));
    FIND(const void *, CFDataGetBytePtr, (void *));
    FIND(long, CFDataGetLength, (void *));
    FIND(int, IOServiceGetBusyState, (u32, u32 *));

    u32 iterator = 0, service;
    int error = IOServiceGetMatchingServices(0, IOServiceMatching(argv[1]), &iterator);
    int count = 0;
    if (error) {
        print("matching failed %x\n", error);
    }

    while (iterator && (service = IOIteratorNext(iterator))) {
        char class[128] = "", name[128] = "", path[512] = "";
        u32 busy = 0;
        count++;
        IOObjectGetClass(service, class);
        IORegistryEntryGetName(service, name);
        IORegistryEntryGetPath(service, "IOService", path);
        IOServiceGetBusyState(service, &busy);
        print("%s <%s> busy=%u\n", name, class, busy);
        print("  %s\n", path);

        if (argc > 2) {
            void *properties = 0;
            error = IORegistryEntryCreateCFProperties(service, &properties, 0, 0);
            if (error || !properties) {
                print("  properties failed %x\n", error);
                continue;
            }
            void *xml = CFPropertyListCreateXMLData(0, properties);
            if (xml) {
                write(1, CFDataGetBytePtr(xml), CFDataGetLength(xml));
                write(1, "\n", 1);
            } else {
                print("  properties not representable as a plist\n");
            }
        }
    }
    print("%d service(s) of class %s\n", count, argv[1]);
    return 0;
}
