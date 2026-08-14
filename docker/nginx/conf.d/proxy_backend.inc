# 转发到 API 的公共配置，被 default.conf 里的 /api/ 和 /resource/ 两处 include。
# 文件名不用 .conf 后缀：conf.d 整个目录被 nginx 默认配置以 *.conf 通配 include，
# 叫 .conf 的话这段会被当成独立配置在 http 段加载一次，启动直接报错。

proxy_pass http://skroc_api;
proxy_http_version 1.1;

proxy_set_header Host $http_host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
# 应用只在 TRUST_PROXY=true 时才认上面这个头。开之前先确认流量只能从这层进来，
# 否则伪造一个头就能换一个"新 IP"，按 IP 的限流等于没开。
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection $connection_upgrade;

# WebSocket 和 SSE 是长连接，默认的 60 秒读超时会把它们掐断，表现为每分钟重连一次
proxy_read_timeout 86400s;
proxy_send_timeout 86400s;

# 事件流不能缓冲，缓冲了就是"本地正常、生产收不到"。应用已经带了 X-Accel-Buffering:
# no，这里再钉一次，免得哪天那个头没带上。代价是普通接口的响应也不再攒着发，
# 对 API 来说无所谓。
proxy_buffering off;
