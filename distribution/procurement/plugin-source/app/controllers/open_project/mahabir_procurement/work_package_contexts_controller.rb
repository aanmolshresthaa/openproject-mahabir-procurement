# frozen_string_literal: true

require "open_project/mahabir_procurement/internal_client"
require "open_project/mahabir_procurement/assignment_candidates"

module OpenProject
  module MahabirProcurement
    class WorkPackageContextsController < ::ApplicationController
      MEMBER_PAGE_SIZE = 50
      MAX_DRAFT_BYTES = 262_144

      authorization_checked! :show, :service_context, :index_requests, :create_request, :assignment_candidates
      before_action :load_visible_work_package

      def show
        project = @work_package.project
        can_view_members = current_user.allowed_in_project?(:view_members, project)
        after_id = Integer(params.fetch(:after_member_id, "0"), 10, exception: false)
        return head :bad_request unless after_id&.between?(0, 2**63 - 1)

        members = can_view_members ? member_page(project, after_id) : []
        render json: {
          user_id: current_user.id,
          work_package_id: @work_package.id,
          project_id: project.id,
          can_view_members: can_view_members,
          candidates: members.first(MEMBER_PAGE_SIZE).map { |user| { id: user.id, name: user.name } },
          next_member_id: members.length > MEMBER_PAGE_SIZE ? members[MEMBER_PAGE_SIZE - 1].id : nil
        }
      end

      def service_context
        reachable = InternalClient.new.work_package_context_reachable?(
          actor_id: current_user.id,
          project_id: @work_package.project_id,
          work_package_id: @work_package.id
        )
        head(reachable ? :no_content : :bad_gateway)
      end

      def assignment_candidates
        candidates = AssignmentCandidates.new(@work_package, current_user)
        return head :forbidden unless candidates.allowed?

        query = params.fetch(:q, "")
        after_id = Integer(params.fetch(:after_id, "0"), 10, exception: false)
        return head :bad_request unless query.is_a?(String) && query.bytesize <= 200 && !query.include?("\0") &&
                                        after_id&.between?(0, AssignmentCandidates::MAX_ID)

        render json: candidates.page(query.squish, after_id)
      end

      def index_requests
        before_id = params[:before_id]
        if before_id && (!before_id.is_a?(String) || !before_id.match?(/\A[1-9][0-9]{0,18}\z/) || before_id.to_i > 2**63 - 1)
          return render json: { detail: "Invalid page cursor" }, status: :unprocessable_entity
        end

        response = InternalClient.new.list_requests(**task_scope, before_id: before_id)
        return head :bad_gateway unless response.code == "200"

        render body: response.body, content_type: "application/json"
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def create_request
        return head :unsupported_media_type unless request.media_type == "application/json"
        return head :content_too_large if request.content_length.to_i > MAX_DRAFT_BYTES

        retry_key = request.headers["Idempotency-Key"]
        unless retry_key&.match?(/\A[A-Za-z0-9_-]{1,128}\z/)
          return render json: { detail: "Valid idempotency key required" }, status: :unprocessable_entity
        end

        body = request.raw_post
        return head :content_too_large if body.bytesize > MAX_DRAFT_BYTES

        error = AssignmentCandidates.new(@work_package, current_user).validation_error(body)
        return render json: { detail: error }, status: :unprocessable_entity if error

        response = InternalClient.new.create_draft(**task_scope, body: body, retry_key: retry_key)
        return head :bad_gateway unless %w[201 409 413 422].include?(response.code)

        render body: response.body, content_type: "application/json", status: response.code.to_i
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      private

      def handle_unverified_request
        return head :unprocessable_entity if action_name == "create_request"

        super
      end

      def task_scope
        { actor_id: current_user.id, project_id: @work_package.project_id, work_package_id: @work_package.id }
      end

      def load_visible_work_package
        no_store
        return head :unauthorized unless current_user.logged?

        @work_package = WorkPackage.visible(current_user).find_by(id: params[:work_package_id])
        head :not_found unless @work_package
      end

      def member_page(project, after_id)
        project.users.active.where("users.id > ?", after_id).reorder(:id).distinct.limit(MEMBER_PAGE_SIZE + 1).to_a
      end
    end
  end
end
