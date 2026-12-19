# syntax=docker/dockerfile:1
ARG OPENPROJECT_VERSION=18.0.2
FROM openproject/openproject:${OPENPROJECT_VERSION} AS plugin

ARG PROCUREMENT_PLUGIN_VERSION=0.0.1
ARG PROCUREMENT_PLUGIN_SHA256

RUN set -eu; \
    test -n "${PROCUREMENT_PLUGIN_SHA256}"; \
    gem_name="openproject-mahabir-procurement-${PROCUREMENT_PLUGIN_VERSION}.gem"; \
    curl -fsSL "https://github.com/aanmolshresthaa/openproject-mahabir-procurement/releases/download/v${PROCUREMENT_PLUGIN_VERSION}/${gem_name}" -o "/tmp/${gem_name}"; \
    printf '%s  %s\n' "${PROCUREMENT_PLUGIN_SHA256}" "/tmp/${gem_name}" | sha256sum -c -; \
    mkdir -p /app/vendor/plugins; \
    gem unpack "/tmp/${gem_name}" --target /app/vendor/plugins; \
    gem unpack "/tmp/${gem_name}" --spec --target /app/vendor/plugins; \
    mv "/app/vendor/plugins/openproject-mahabir-procurement-${PROCUREMENT_PLUGIN_VERSION}" /app/vendor/plugins/openproject-mahabir-procurement; \
    mv "/app/vendor/plugins/openproject-mahabir-procurement-${PROCUREMENT_PLUGIN_VERSION}.gemspec" /app/vendor/plugins/openproject-mahabir-procurement/openproject-mahabir-procurement.gemspec; \
    printf '%s\n' 'group :opf_plugins do' \
      "  gem \"openproject-mahabir-procurement\", \"= ${PROCUREMENT_PLUGIN_VERSION}\", path: \"/app/vendor/plugins/openproject-mahabir-procurement\", require: \"open_project/mahabir_procurement\"" \
      'end' > /app/Gemfile.plugins; \
    rm "/tmp/${gem_name}"

RUN bundle config unset deployment \
 && bundle install \
 && bundle config set deployment true

RUN rm -f config/frontend_assets.manifest.json db/schema_cache.yml \
 && ./docker/prod/setup/precompile-assets.sh \
 && grep -F "openproject-mahabir-procurement/main" frontend/src/app/features/plugins/linked-plugins.module.ts \
 && test -s config/frontend_assets.manifest.json

FROM openproject/openproject:${OPENPROJECT_VERSION}-slim

COPY --from=plugin /usr/bin/git /usr/bin/git
COPY --chown=$APP_USER:$APP_USER --from=plugin /app/vendor/bundle /app/vendor/bundle
COPY --chown=$APP_USER:$APP_USER --from=plugin /usr/local/bundle /usr/local/bundle
COPY --chown=$APP_USER:$APP_USER --from=plugin /app/public/assets /app/public/assets
COPY --chown=$APP_USER:$APP_USER --from=plugin /app/config/frontend_assets.manifest.json /app/config/frontend_assets.manifest.json
COPY --chown=$APP_USER:$APP_USER --from=plugin /app/Gemfile.* /app/
COPY --chown=$APP_USER:$APP_USER --from=plugin /app/vendor/plugins /app/vendor/plugins
