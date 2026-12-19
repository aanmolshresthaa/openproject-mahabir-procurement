# frozen_string_literal: true

require "open_project/mahabir_procurement/internal_client"

module OpenProject
  module MahabirProcurement
    class InboxController < ::ApplicationController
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

        render json: inbox_page(bucket, cursor&.to_i, counts_only == "1")
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      private

      def valid_cursor?(cursor)
        cursor.nil? || (cursor.is_a?(String) && cursor.match?(/\A[1-9][0-9]{0,18}\z/) && cursor.to_i <= 2**63 - 1)
      end

      def inbox_page(bucket, before_id, counts_only)
        counts = { "action" => 0, "waiting" => 0 }
        rows = []
        client = InternalClient.new
        cursor = nil
        loop do
          candidates = client.inbox_candidates(actor_id: current_user.id, before_id: cursor)
          visible_rows(candidates.fetch("requests")).each do |candidate, work_package|
            kind = candidate.fetch("bucket")
            counts[kind] += 1
            if !counts_only && kind == bucket && rows.length <= PAGE_SIZE && (before_id.nil? || candidate["id"] < before_id)
              rows << inbox_row(candidate, work_package)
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
        { action_count: counts["action"], waiting_count: counts["waiting"], requests: page,
          next_before_id: rows.length > PAGE_SIZE ? page.last.fetch("id") : nil }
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

      def inbox_row(candidate, work_package)
        path = project_work_package_path(work_package.project, work_package)
        candidate.slice("id", "project_id", "work_package_id", "title", "status", "relation", "bucket", "action")
          .merge("work_package_subject" => work_package.subject,
                 "work_package_url" => "#{path}/procurement?procurement_request_id=#{candidate.fetch('id')}")
      end
    end
  end
end
