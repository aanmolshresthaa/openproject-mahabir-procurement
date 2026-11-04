ARG OPENPROJECT_TAG=17.0.2
FROM openproject/openproject:${OPENPROJECT_TAG}

# The procurement gem is deliberately UI-only. It must not contain migrations
# or persistence models; all procurement state belongs to procurement-db.
COPY Gemfile.plugins /app/Gemfile.plugins
COPY plugins/openproject-mahabir-procurement /app/vendor/plugins/openproject-mahabir-procurement

RUN bundle config unset deployment \
 && bundle install \
 && bundle config set deployment 'true'
RUN rm -f config/frontend_assets.manifest.json db/schema_cache.yml \
 && ./docker/prod/setup/precompile-assets.sh
