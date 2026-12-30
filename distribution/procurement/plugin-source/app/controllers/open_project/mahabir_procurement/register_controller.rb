# frozen_string_literal: true

require "open_project/mahabir_procurement/request_listing"

module OpenProject
  module MahabirProcurement
    class RegisterController < ::ApplicationController
      include RequestListing

      menu_item :mahabir_procurement_register
      before_action :require_login, :no_store, :load_project
      authorization_checked! :show, :index

      def show; end

      def index
        cursor = params[:before_id]
        if cursor && !(cursor.is_a?(String) && cursor.match?(/\A[1-9][0-9]{0,18}\z/) && cursor.to_i <= 2**63 - 1)
          return head :unprocessable_entity
        end

        page = InternalClient.new.project_requests(actor_id: current_user.id, project_id: @project.id,
                                                   before_id: cursor&.to_i)
        candidates = page.fetch("requests")
        packages = WorkPackage.visible(current_user).where(project_id: @project.id, id: candidates.pluck("work_package_id"))
          .includes(:project).index_by(&:id)
        rows = candidates.filter_map do |candidate|
          package = packages[candidate["work_package_id"]]
          next unless package && candidate["project_id"] == @project.id
          next if candidate["status"] == "draft" && candidate["requester_user_id"] != current_user.id

          [candidate, package]
        end
        people = visible_people(rows)
        render json: { requests: rows.map { |candidate, package| listing_row(candidate, package, people) },
                       next_before_id: page["next_before_id"] }
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      private

      def load_project
        id = params[:project_id].to_s
        @project = Project.visible(current_user).find_by(id.match?(/\A\d+\z/) ? { id: id } : { identifier: id })
        head :not_found unless @project && current_user.allowed_in_project?(:view_work_packages, @project)
      end
    end
  end
end
