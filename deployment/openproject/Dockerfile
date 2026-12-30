# syntax=docker/dockerfile:1
ARG OPENPROJECT_VERSION=18.0.2
FROM openproject/openproject:${OPENPROJECT_VERSION} AS plugin

# QA builds use the OpenProject 18 source from this branch.
COPY --chown=$APP_USER:$APP_USER distribution/procurement/plugin-source/ /app/vendor/plugins/openproject-mahabir-procurement/
RUN set -eu; \
    printf '%s\n' 'group :opf_plugins do' \
      "  gem \"openproject-mahabir-procurement\", path: \"/app/vendor/plugins/openproject-mahabir-procurement\", require: \"open_project/mahabir_procurement\"" \
      'end' > /app/Gemfile.plugins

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
