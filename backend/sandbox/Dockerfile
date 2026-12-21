# Gantry execute 沙箱镜像：Node 20（技能 CLI）+ python3（用户代码）+ git。
# 预构建镜像发布于 registry.cn-beijing.aliyuncs.com/changkang/gantry-sandbox:latest
# （默认自动拉取）；拉取失败时后端用本文件本地构建，也可 GANTRY_SANDBOX_IMAGE 覆盖。
FROM node:20-slim

# apt 源可构建时覆盖（如国内网络：--build-arg APT_MIRROR=mirrors.ustc.edu.cn），
# 后端通过 GANTRY_SANDBOX_APT_MIRROR 自动传入。
ARG APT_MIRROR=deb.debian.org
RUN sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends python3 git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

CMD ["sleep", "infinity"]