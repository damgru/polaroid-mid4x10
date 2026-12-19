// The two isolated guests use different DHCP servers and network ranges.
static int dhcp(int fd, const char *dev, struct in_addr *wifi_lease)
{
    struct ifreq req = {0};
    strlcpy(req.ifr_name, dev, IFNAMSIZ);
    CHECK(ioctl(fd, SIOCGIFHWADDR, &req) == 0);
    int yes = 1;
    CHECK(setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &yes, sizeof(yes)) == 0);
    CHECK(setsockopt(fd, SOL_SOCKET, SO_BINDTODEVICE, dev, strlen(dev) + 1) == 0);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_port = htons(68)};
    struct sockaddr_in dst = {.sin_family = AF_INET, .sin_port = htons(67),
                              .sin_addr.s_addr = INADDR_BROADCAST};
    CHECK(bind(fd, (void *)&local, sizeof(local)) == 0);
    unsigned char msg[300] = {1, 1, 6, 0, 'M', 'I', 'D', '4', 0, 0, 0x80,
                              [236] = 99, 130, 83, 99, 53, 1, 1, 255};
    memcpy(msg + 28, req.ifr_hwaddr.sa_data, 6);
    for (int step = 0; step < 2; step++) {
        unsigned char reply[1500];
        struct pollfd wait = {.fd = fd, .events = POLLIN};
        // The guest link can drop the first broadcast while the carrier comes up.
        for (int attempt = 0; attempt < 4; attempt++) {
            CHECK(sendto(fd, msg, sizeof(msg), 0, (void *)&dst, sizeof(dst)) == sizeof(msg));
            int ready = poll(&wait, 1, 250 << attempt);
            CHECK(ready >= 0);
            if (ready) break;
        }
        CHECK(wait.revents & POLLIN);
        struct sockaddr_in sender = {0};
        socklen_t slen = sizeof(sender);
        ssize_t size = recvfrom(fd, reply, sizeof(reply), 0, (void *)&sender, &slen);
        CHECK(sender.sin_family == AF_INET && sender.sin_port == htons(67));
        CHECK(size >= 244 && reply[0] == 2 && !memcmp(reply + 4, msg + 4, 4));
        CHECK(!memcmp(reply + 28, msg + 28, 6) && !memcmp(reply + 236, msg + 236, 4));
        if (!wifi_lease)
            CHECK(reply[16] == 10 && reply[17] == 0 && reply[18] == 2 && reply[19] >= 15);
        int type = 0;
        uint32_t duration = 0, mask = 0;
        const unsigned char *server = NULL;
        for (ssize_t i = 240; i < size && reply[i] != 255;) {
            unsigned code = reply[i++];
            if (!code) continue;
            CHECK(i < size);
            unsigned len = reply[i++];
            CHECK(i + len <= size);
            if (code == 53 && len == 1) type = reply[i];
            if (code == 54 && len == 4) server = reply + i;
            if (code == 1 && len == 4) memcpy(&mask, reply + i, 4);
            if (code == 51 && len == 4) memcpy(&duration, reply + i, 4);
            i += len;
        }
        CHECK(type == (step ? 5 : 2) && server);
        if (wifi_lease) {
            CHECK(sender.sin_addr.s_addr == inet_addr("192.0.2.1") &&
                  !memcmp(server, &sender.sin_addr, 4));
            CHECK(reply[16] == 192 && reply[17] == 0 && reply[18] == 2 && reply[19] == 2);
            CHECK(ntohl(duration) == 3600 && ntohl(mask) == 0xffffff00);
            printf("DHCP %s 192.0.2.2 from 192.0.2.1 lease 3600s\n", step ? "ACK" : "OFFER");
        }
        if (!step) {
            msg[242] = 3;
            msg[243] = 50;
            msg[244] = 4;
            memcpy(msg + 245, reply + 16, 4);
            msg[249] = 54;
            msg[250] = 4;
            memcpy(msg + 251, server, 4);
            msg[255] = 255;
        } else {
            CHECK(!memcmp(msg + 245, reply + 16, 4) && !memcmp(msg + 251, server, 4));
        }
    }
    struct sockaddr_in *address = (struct sockaddr_in *)&req.ifr_addr;
    address->sin_family = AF_INET;
    memcpy(&address->sin_addr, msg + 245, 4);
    CHECK(ioctl(fd, SIOCSIFADDR, &req) == 0);
    CHECK(ioctl(fd, SIOCGIFADDR, &req) == 0 && !memcmp(&address->sin_addr, msg + 245, 4));
    if (wifi_lease)
        *wifi_lease = address->sin_addr;
    return 1;
}
