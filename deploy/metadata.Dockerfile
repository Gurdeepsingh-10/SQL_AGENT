FROM postgres:16-alpine
RUN apk add --no-cache openssl
COPY metadata-entrypoint.sh /usr/local/bin/staging-entrypoint
RUN chmod 755 /usr/local/bin/staging-entrypoint
ENTRYPOINT ["/usr/local/bin/staging-entrypoint"]
CMD ["postgres"]
