# frozen_string_literal: true

require "open_project/mahabir_procurement/internal_client"
require "open_project/mahabir_procurement/assignment_candidates"
require "open_project/mahabir_procurement/delivery"
require "tempfile"

module OpenProject
  module MahabirProcurement
    class RequestAccessController < ::ApplicationController
      MAX_DRAFT_BYTES = 262_144
      MAX_LOCK_VERSION = 2**31 - 1
      MAX_ATTACHMENT_BYTES = 100 * 1024 * 1024
      DECISION_FIELDS = %w[revision_number lock_version stage outcome reason].freeze
      DECISION_OUTCOMES = %w[approved changes_requested rejected].freeze

      authorization_checked! :show, :detail, :draft, :update_draft, :submit_request, :review, :decide_request,
                             :timeline, :add_comment, :revision, :handoff, :attachments, :upload_attachment,
                             :download_attachment, :remove_attachment
      before_action :load_request_scope

      def show
        readable = @client.request_readable?(**@request_scope)
        head(readable ? :no_content : :not_found)
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def detail
        response = @client.request_detail(**@request_scope)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless response.code == "200"

        render body: response.body, content_type: "application/json"
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def draft
        response = @client.draft_detail(**@request_scope)
        return render_draft_response(response) unless response.code == "200"

        payload = JSON.parse(response.body)
        payload["assignments"] = AssignmentCandidates.new(@work_package, current_user).enrich(payload.fetch("assignments", []))
        enrich_timeline_actors([payload["change_request"]]) if payload["change_request"]
        render json: payload
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      def update_draft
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

        render_draft_response(@client.edit_draft(**@request_scope, body: body, retry_key: retry_key))
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def submit_request
        return head :unsupported_media_type unless request.media_type == "application/json"
        return head :content_too_large if request.content_length.to_i > MAX_DRAFT_BYTES

        retry_key = request.headers["Idempotency-Key"]
        unless retry_key&.match?(/\A[A-Za-z0-9_-]{1,128}\z/)
          return render json: { detail: "Valid idempotency key required" }, status: :unprocessable_entity
        end

        body = request.raw_post
        return head :content_too_large if body.bytesize > MAX_DRAFT_BYTES

        lock_version = submission_lock_version(body)
        unless lock_version
          return render json: { detail: "Provide only a valid lock_version" }, status: :unprocessable_entity
        end

        preflight = @client.draft_detail(**@request_scope)
        return head :not_found if preflight.code == "404"

        evidence = submission_evidence(preflight)
        response = @client.submit_request(**@request_scope, lock_version: lock_version,
                                          eligible_assignments: evidence, retry_key: retry_key)
        return render_draft_response(response) unless response.code == "200"

        render_workflow_result(response)
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      def review
        render_review_response(@client.review_detail(**@request_scope, may_decide: active_project_member?))
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def decide_request
        return head :forbidden unless active_project_member?
        return head :unsupported_media_type unless request.media_type == "application/json"
        return head :content_too_large if request.content_length.to_i > MAX_DRAFT_BYTES

        retry_key = request.headers["Idempotency-Key"]
        unless retry_key&.match?(/\A[A-Za-z0-9_-]{1,128}\z/)
          return render json: { detail: "Valid idempotency key required" }, status: :unprocessable_entity
        end

        body = request.raw_post
        return head :content_too_large if body.bytesize > MAX_DRAFT_BYTES

        decision = decision_payload(body)
        unless decision
          return render json: { detail: "Provide a valid revision, lock version, stage, outcome, and optional reason" },
                        status: :unprocessable_entity
        end

        preflight = @client.review_detail(**@request_scope, may_decide: true)
        return render_review_response(preflight) unless preflight.code == "200"

        recipients = decision_recipients(JSON.parse(preflight.body), decision)
        handoff = {}
        if decision.values_at("stage", "outcome") == %w[final_approver approved] && handoff_mailbox
          handoff[:handoff_recipient] = handoff_mailbox
        end
        response = @client.decide_request(**@request_scope, may_decide: true, decision: decision,
                                          notification_recipients: recipients, retry_key: retry_key, **handoff)
        return render_review_response(response) unless response.code == "200"

        render_workflow_result(response)
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      def handoff
        return head :forbidden unless current_user.active? && Member.of_project(@work_package.project_id).exists?(user_id: current_user.id)
        return head :unprocessable_entity unless request.raw_post.empty?

        if Delivery.demo_gmail? && !Delivery.demo_gmail_ready?
          return render json: { detail: "Configure the demo Gmail sender, app password, and handoff mailbox." },
                        status: :service_unavailable
        end

        mailbox = handoff_mailbox
        return render json: { detail: "The procurement mailbox is not configured." }, status: :service_unavailable unless mailbox

        response = @client.prepare_handoff(**@request_scope, may_decide: true, recipient: mailbox)
        return render_review_response(response) unless response.code == "200"

        payload = JSON.parse(response.body)
        result = payload["event_id"] ? delivery.deliver_event(payload["event_id"]) : { "status" => payload.fetch("status") }
        render json: result
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      def attachments
        revision = attachment_revision
        return head :unprocessable_entity unless revision

        render_attachment_response(@client.list_attachments(**@request_scope, revision: revision))
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def upload_attachment
        return head :unsupported_media_type unless request.media_type == "application/octet-stream"
        return head :content_too_large if request.content_length.to_i > MAX_ATTACHMENT_BYTES
        return head :unprocessable_entity unless request.content_length.to_i.positive?

        version = attachment_version
        retry_key = request.headers["Idempotency-Key"]
        filename = URI::DEFAULT_PARSER.unescape(request.headers["X-Procurement-Filename"].to_s).force_encoding(Encoding::UTF_8)
        unless version && retry_key&.match?(/\A[A-Za-z0-9_-]{1,128}\z/) && filename.valid_encoding? &&
               filename.present? && filename.bytesize <= 255 && !filename.match?(%r{[/\\[:cntrl:]]})
          return head :unprocessable_entity
        end

        preflight = @client.draft_detail(**@request_scope)
        return render_attachment_response(preflight) unless preflight.code == "200"

        stream = request.body
        digest = Digest::SHA256.new
        size = 0
        while (chunk = stream.read(64 * 1024))
          size += chunk.bytesize
          return head :content_too_large if size > MAX_ATTACHMENT_BYTES

          digest.update(chunk)
        end
        return head :unprocessable_entity unless size == request.content_length.to_i

        stream.rewind
        render_attachment_response(@client.upload_attachment(**@request_scope, stream: stream, filename: filename,
                                                               size_bytes: size, body_digest: digest.hexdigest,
                                                               lock_version: version, retry_key: retry_key))
      rescue InternalClient::Unavailable, IOError
        head :bad_gateway
      end

      def download_attachment
        revision = attachment_revision
        return head :unprocessable_entity unless revision

        file = Tempfile.new("procurement-attachment", binmode: true)
        response = @client.download_attachment(**@request_scope, revision: revision,
                                                attachment_id: params[:attachment_id]) do |upstream|
          next unless upstream.code == "200"

          upstream.read_body do |chunk|
            raise InternalClient::Unavailable if file.pos + chunk.bytesize > MAX_ATTACHMENT_BYTES

            file.write(chunk)
          end
        end
        return head :not_found if response.code == "404"
        return head :conflict if response.code == "409"
        return head :bad_gateway unless response.code == "200" && response["Content-Disposition"].present? &&
                                        file.pos == response["Content-Length"].to_i

        file.rewind
        self.content_type = "application/octet-stream"
        headers["Content-Disposition"] = response["Content-Disposition"]
        headers["Content-Length"] = response["Content-Length"]
        headers["X-Content-Type-Options"] = "nosniff"
        temp = file
        chunks = Enumerator.new do |output|
          while (chunk = temp.read(64 * 1024))
            output << chunk
          end
        end
        self.response_body = Rack::BodyProxy.new(chunks) { temp.close! }
        file = nil
      rescue InternalClient::Unavailable, IOError, SystemCallError
        head :bad_gateway
      ensure
        file&.close!
      end

      def remove_attachment
        version = attachment_version
        return head :unprocessable_entity unless version

        render_attachment_response(@client.remove_attachment(**@request_scope, attachment_id: params[:attachment_id],
                                                               lock_version: version))
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def revision
        revision_number = Integer(params[:revision_number], 10)
        return head :not_found unless revision_number.between?(1, MAX_LOCK_VERSION)

        response = @client.request_revision(**@request_scope, revision_number: revision_number)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless response.code == "200"

        render body: response.body, content_type: "application/json"
      rescue InternalClient::Unavailable
        head :bad_gateway
      end

      def timeline
        cursor = params[:before_id]
        if cursor && (!cursor.is_a?(String) || !cursor.match?(/\A[1-9][0-9]{0,18}\z/) || cursor.to_i > 2**63 - 1)
          return render json: { detail: "Invalid page cursor" }, status: :unprocessable_entity
        end

        response = @client.request_timeline(**@request_scope, may_comment: active_project_member?, before_id: cursor)
        return render_timeline_error(response) unless response.code == "200"

        payload = JSON.parse(response.body)
        raise InternalClient::Unavailable unless payload.is_a?(Hash) && payload["events"].is_a?(Array)

        enrich_timeline_actors(payload["events"])
        render json: payload
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      def add_comment
        return head :unsupported_media_type unless request.media_type == "application/json"
        return head :content_too_large if request.content_length.to_i > MAX_DRAFT_BYTES

        retry_key = request.headers["Idempotency-Key"]
        unless retry_key&.match?(/\A[A-Za-z0-9_-]{1,128}\z/)
          return render json: { detail: "Valid idempotency key required" }, status: :unprocessable_entity
        end

        body = request.raw_post
        return head :content_too_large if body.bytesize > MAX_DRAFT_BYTES

        response = @client.add_comment(**@request_scope, may_comment: active_project_member?, body: body, retry_key: retry_key)
        return render_timeline_error(response) unless response.code == "201"

        event = JSON.parse(response.body)
        enrich_timeline_actors([event])
        render json: event, status: :created
      rescue InternalClient::Unavailable, JSON::ParserError
        head :bad_gateway
      end

      private

      def handle_unverified_request
        if %w[update_draft submit_request decide_request add_comment handoff upload_attachment remove_attachment].include?(action_name)
          return head :unprocessable_entity
        end

        super
      end

      def attachment_revision
        revision = params[:revision]
        return revision if revision == "draft"
        return unless revision.is_a?(String) && revision.match?(/\A[1-9][0-9]{0,9}\z/) && revision.to_i <= MAX_LOCK_VERSION

        revision
      end

      def attachment_version
        header = request.headers["X-Procurement-Version"]
        return unless header&.match?(/\A[1-9][0-9]{0,9}\z/) && header.to_i <= MAX_LOCK_VERSION

        header.to_i
      end

      def render_attachment_response(response)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless %w[200 201 409 413 422].include?(response.code)

        render body: response.body, content_type: "application/json", status: response.code.to_i
      end

      def render_workflow_result(response)
        payload = JSON.parse(response.body)
        event_id = payload.delete("notification_event_id")
        delivery.deliver_event(event_id) if event_id
        render json: payload
      end

      def handoff_mailbox
        return if Delivery.demo_gmail? && !Delivery.demo_gmail_ready?

        mailbox = ENV["MAHABIR_PROCUREMENT_MAILBOX"].presence
        mailbox ||= "procurement@mahabir.demo" if ENV["MAHABIR_DEVELOPMENT_INSTANCE"] == "true"
        mailbox if mailbox && mailbox.bytesize <= 320 && mailbox.match?(/\A[^@\s<>,;:[:cntrl:]]+@[^@\s<>,;:[:cntrl:]]+\z/)
      end

      def delivery
        url = project_work_package_url(@work_package.project, @work_package, host: Setting.host_name, protocol: Setting.protocol)
        request_url = "#{url}/procurement?procurement_request_id=#{@request_scope.fetch(:procurement_request_id)}"
        Delivery.new(@client, @request_scope, request_url)
      end

      def enrich_timeline_actors(events)
        raise InternalClient::Unavailable unless events.all?(Hash)

        users = {}
        ids = events.filter_map { |event| event["actor_user_id"] }.uniq - [current_user.id]
        if ids.any? && current_user.allowed_in_project?(:view_members, @work_package.project)
          users = @work_package.project.users.active.where(id: ids).index_by(&:id)
        end
        users[current_user.id] = current_user

        events.each do |event|
          id = event["actor_user_id"]
          event["actor_name"] = id ? (users[id]&.name || "User ##{id}") : "System"
        end
      end

      def render_timeline_error(response)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless %w[403 409 413 422].include?(response.code)

        render body: response.body, content_type: "application/json", status: response.code.to_i
      end

      def submission_lock_version(body)
        payload = JSON.parse(body)
        return unless payload.is_a?(Hash) && payload.keys == ["lock_version"]

        version = payload["lock_version"]
        version if version.is_a?(Integer) && version.between?(1, MAX_LOCK_VERSION)
      rescue JSON::ParserError
        nil
      end

      def submission_evidence(preflight)
        # An owner may be retrying a submission after the draft became frozen.
        # The service must check the receipt before requiring editable state.
        return [] if preflight.code == "409"
        raise InternalClient::Unavailable unless preflight.code == "200"

        payload = JSON.parse(preflight.body)
        raise InternalClient::Unavailable unless payload.is_a?(Hash) && payload["assignments"].is_a?(Array)

        AssignmentCandidates.new(@work_package, current_user).submission_evidence(payload["assignments"])
      end

      def active_project_member?
        @work_package.project.users.active.exists?(current_user.id)
      end

      def decision_payload(body)
        payload = JSON.parse(body)
        return unless payload.is_a?(Hash) && (payload.keys - DECISION_FIELDS).empty?
        return unless %w[revision_number lock_version].all? { |key| valid_decision_version?(payload[key]) }
        return unless AssignmentCandidates::STAGES.include?(payload["stage"]) && DECISION_OUTCOMES.include?(payload["outcome"])
        return unless payload["reason"].nil? || payload["reason"].is_a?(String)

        payload
      rescue JSON::ParserError
        nil
      end

      def valid_decision_version?(value)
        value.is_a?(Integer) && value.between?(1, MAX_LOCK_VERSION)
      end

      def decision_recipients(review, decision)
        raise InternalClient::Unavailable unless review.is_a?(Hash)

        ids = if decision["outcome"] != "approved"
                [review["requester_user_id"]]
              elsif decision["stage"] == "reviewer"
                assignments = review["assignments"]
                raise InternalClient::Unavailable unless assignments.is_a?(Array)

                assignments.filter_map { |assignment| assignment["user_id"] if assignment["stage"] == "final_approver" }
              else
                []
              end

        recipients = decision["outcome"] == "approved" ? @work_package.project.users.active : User.active
        recipients.where(id: ids).filter_map do |user|
          email = user.mail.presence if @work_package.visible?(user)
          { user_id: user.id, email: email } if email
        end
      end

      def render_review_response(response)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless %w[200 403 409 422].include?(response.code)

        render body: response.body, content_type: "application/json", status: response.code.to_i
      end

      def render_draft_response(response)
        return head :not_found if response.code == "404"
        return head :bad_gateway unless %w[200 409 413 422].include?(response.code)

        render body: response.body, content_type: "application/json", status: response.code.to_i
      end

      def load_request_scope
        no_store
        return head :unauthorized unless current_user.logged?

        request_id = Integer(params[:procurement_request_id], 10)
        return head :not_found unless request_id.between?(1, 2**63 - 1)

        @client = InternalClient.new
        location = @client.request_location(actor_id: current_user.id, procurement_request_id: request_id)
        return head :not_found unless location

        @work_package = WorkPackage.visible(current_user).find_by(id: location.fetch("work_package_id"))
        return head :not_found unless @work_package && @work_package.project_id == location.fetch("project_id")

        @request_scope = { actor_id: current_user.id, project_id: @work_package.project_id,
                           work_package_id: @work_package.id, procurement_request_id: request_id }
      rescue InternalClient::Unavailable
        head :bad_gateway
      end
    end
  end
end
