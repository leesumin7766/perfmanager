# perfmanager 시험용 Linux. tester는 SSH 키로만, pwtester는 비밀번호로만 접속한다.
FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-server procps \
 && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
 && mkdir -p /run/sshd \
 && useradd -m -s /bin/bash tester \
 && useradd -m -s /bin/bash pwtester \
 && install -d -m 700 -o tester -g tester /home/tester/.ssh \
 && printf 'PasswordAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/00-perfmanager.conf \
 && printf 'Match User pwtester\n    PasswordAuthentication yes\n' >> /etc/ssh/sshd_config
# 서버 키, 접속 키, 비밀번호는 이미지에 넣지 않고 실행할 때 준비한다.
CMD ["sh", "-c", "ssh-keygen -A && install -m 600 -o tester -g tester /run/test-key.pub /home/tester/.ssh/authorized_keys && printf 'pwtester:%s\\n' \"$(cat /run/test-password)\" | chpasswd && exec /usr/sbin/sshd -D -e"]
