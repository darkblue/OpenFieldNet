FROM nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
COPY LICENSE NOTICE /usr/share/nginx/html/
COPY deployments/nginx.conf /etc/nginx/conf.d/default.conf
COPY apps/dashboard/dist/ /usr/share/nginx/html/
RUN chmod -R a+rX /usr/share/nginx/html
