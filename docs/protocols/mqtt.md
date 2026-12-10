# MQTT 5

默认 Paho MQTT 5 通过 mTLS 向 Mosquitto 发布设备遥测、站点观察和独立的模拟操作回执。TLS 身份由证书 CN 交付给 broker，预先限定主题 ACL。保留可替代实时数据的 QoS 0，重要操作收件使用现有独立策略。QoS 1/2 比较仅在基准测试主题启用。

TCP ACK 表示网络栈接受字节。MQTT PUBACK 或 PUBCOMP 表示协议级交互。订阅者收到后才记录观察；SQL 事务完成后才记录持久化。重复和乱序按设备会话与源序列处理，QoS 2 不代替业务幂等。普通遥测主题只允许规定的遥测字节和结构化消息，媒体流独立走 WebRTC/RTSP。

[三种 QoS 的实际实验](https://github.com/darkblue/OpenFieldNet/actions/runs/48482966379)
