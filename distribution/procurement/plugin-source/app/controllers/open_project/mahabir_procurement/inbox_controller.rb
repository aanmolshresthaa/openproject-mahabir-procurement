# frozen_string_literal: true

require "open_project/mahabir_procurement/request_listing"

module OpenProject
  module MahabirProcurement
    class InboxController < ::ApplicationController
      include RequestListing

      PAGE_SIZE = 50
      BUCKETS = %w[action waiting].freeze

      layout "global", only: :show
      menu_item :mahabir_procurement_inbox
      before_action :require_login, only: :show
      before_action :no_store
      authorization_checked! :show, :index

      def show; end

      def index
        return head :unauthorized unless current_user.logged?

        bucket = params.fetch(:bucket, "action")
        cursor = params[:before_id]
        counts_only = params[:counts_only]
        unless BUCKETS.include?(bucket) && valid_cursor?(cursor) && [nil, "1"].include?(counts_only)
          return render json: { detail: "Invalid inbox filter or cursor" }, status: :unprocessable_entity
        end

        return head :unprocessable_entity unless params[:q].nil? || (params[:q].is_a?(String) && params[:q].bytesize <= 500)
        return head :unprocessable_entity unless valid_cursor?(params[:project_id])

        render json: inbox_page(bucket, cursor&.to_i, counts_only == "1")
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      private

      def valid_cursor?(cursor)
        cursor.nil? || (cursor.is_a?(String) && cursor.match?(/\A[1-9][0-9]{0,18}\z/) && cursor.to_i <= 2**63 - 1)
      end

      def inbox_page(bucket, before_id, counts_only)
        global_action_count = 0
        counts = { "action" => 0, "waiting" => 0 }
        rows = []
        projects = {}
        totals = Hash.new(0)
        unpriced = Hash.new(0)
        search = params[:q].to_s.squish.downcase
        project_id = params[:project_id]&.to_i
        client = InternalClient.new
        cursor = nil
        loop do
          candidates = client.inbox_candidates(actor_id: current_user.id, before_id: cursor)
          visible = visible_rows(candidates.fetch("requests"))
          people = counts_only ? {} : visible_people(visible)
          visible.each do |candidate, work_package|
            # Count only visible requests, before applying the inbox page's filters.
            kind = candidate.fetch("bucket")
            global_action_count += 1 if kind == "action"
            projects[work_package.project_id] = work_package.project.name unless counts_only
            next if project_id && project_id != work_package.project_id
            row = counts_only ? nil : listing_row(candidate, work_package, people)
            next if !counts_only && !search.empty? && !search_match?(row, search)

            counts[kind] += 1
            unless counts_only
              if candidate["estimated_total"]
                totals[kind] += BigDecimal(candidate["estimated_total"])
              else
                unpriced[kind] += 1
              end
            end
            if !counts_only && kind == bucket && rows.length <= PAGE_SIZE && (before_id.nil? || candidate["id"] < before_id)
              rows << row
            end
          end

          next_cursor = candidates["next_before_id"]
          break if next_cursor.nil?
          unless next_cursor.is_a?(Integer) && next_cursor.positive? && (cursor.nil? || next_cursor < cursor)
            raise InternalClient::Unavailable
          end

          cursor = next_cursor
        end

        page = rows.first(PAGE_SIZE)
        { global_action_count: global_action_count,
          action_count: counts["action"], waiting_count: counts["waiting"], requests: page,
          total: totals[bucket].to_d.to_s("F"), unpriced: unpriced[bucket],
          projects: projects.map { |id, name| { id: id, name: name } }.sort_by { |project| project[:name] },
          next_before_id: rows.length > PAGE_SIZE ? page.last.fetch("id") : nil }
      end

      def search_match?(row, search)
        ["PR-#{row['id']}", "##{row['work_package_id']}", row["description"], row["project_name"],
         row["work_package_subject"], row["requester"], row["waiting_on"], row["status"].tr("_", " ")]
          .join(" ").downcase.include?(search)
      end

      def visible_rows(candidates)
        return [] if candidates.empty?

        packages = WorkPackage.visible(current_user).where(id: candidates.pluck("work_package_id")).includes(:project).index_by(&:id)
        assignee_projects = candidates.filter_map { |row| row["project_id"] if row["relation"] == "assignee" }.uniq
        membership_ids = Member.of_any_project.where(project_id: assignee_projects, user_id: current_user.id)
          .distinct.pluck(:project_id).to_set

        candidates.filter_map do |candidate|
          work_package = packages[candidate["work_package_id"]]
          next unless work_package&.project_id == candidate["project_id"]
          next unless candidate["relation"] == "requester" ||
                      (current_user.active? && membership_ids.include?(work_package.project_id))

          [candidate, work_package]
        end
      end
    end
  end
end
