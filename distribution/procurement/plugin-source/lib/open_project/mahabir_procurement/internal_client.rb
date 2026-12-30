# frozen_string_literal: true

require "digest"
require "json"
require "jwt"
require "net/http"
require "securerandom"
require "uri"

module OpenProject
  module MahabirProcurement
    class InternalClient
      class Unavailable < StandardError; end

      def work_package_context_reachable?(actor_id:, project_id:, work_package_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/context"
        signed_get(path, "read_work_package_context", actor_id,
                   project_id: project_id, work_package_id: work_package_id).code == "204"
      rescue Unavailable
        false
      end

      def inbox_candidates(actor_id:, before_id:)
        path = "/internal/v1/inbox"
        path += "?before_id=#{before_id}" if before_id
        response = signed_get(path, "list_inbox_candidates", actor_id)
        read_listing(response)
      end

      def project_requests(actor_id:, project_id:, before_id:)
        path = "/internal/v1/projects/#{project_id}/register"
        path += "?before_id=#{before_id}" if before_id
        read_listing(signed_get(path, "list_project_requests", actor_id, project_id: project_id))
      end

      def request_location(actor_id:, procurement_request_id:)
        response = signed_get("/internal/v1/requests/#{procurement_request_id}/location",
                              "resolve_request_location", actor_id, procurement_request_id: procurement_request_id)
        return if response.code == "404"
        raise Unavailable unless response.code == "200"

        location = JSON.parse(response.body)
        unless location.is_a?(Hash) && %w[project_id work_package_id].all? { |key| positive_id?(location[key]) }
          raise Unavailable
        end

        location
      rescue JSON::ParserError
        raise Unavailable
      end

      def request_readable?(actor_id:, project_id:, work_package_id:, procurement_request_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/access"
        response = signed_get(path, "read_request", actor_id, project_id: project_id,
                              work_package_id: work_package_id, procurement_request_id: procurement_request_id)
        return false if response.code == "404"
        raise Unavailable unless response.code == "204"

        true
      end

      def list_requests(actor_id:, project_id:, work_package_id:, before_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests"
        path += "?before_id=#{before_id}" if before_id
        signed_get(path, "list_requests", actor_id, project_id: project_id, work_package_id: work_package_id)
      end

      def create_draft(actor_id:, project_id:, work_package_id:, body:, retry_key:)
        request = Net::HTTP::Post.new("/internal/v1/work-packages/#{work_package_id}/requests")
        request.content_type = "application/json"
        request.body = body
        signed_request(request, "create_draft", actor_id, project_id: project_id,
                       work_package_id: work_package_id, retry_key: retry_key)
      end

      def request_detail(actor_id:, project_id:, work_package_id:, procurement_request_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}"
        signed_get(path, "request_detail", actor_id, project_id: project_id,
                   work_package_id: work_package_id, procurement_request_id: procurement_request_id)
      end

      def draft_detail(actor_id:, project_id:, work_package_id:, procurement_request_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/draft"
        signed_get(path, "read_draft", actor_id, project_id: project_id,
                   work_package_id: work_package_id, procurement_request_id: procurement_request_id)
      end

      def edit_draft(actor_id:, project_id:, work_package_id:, procurement_request_id:, body:, retry_key:)
        request = Net::HTTP::Put.new("/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/draft")
        request.content_type = "application/json"
        request.body = body
        signed_request(request, "edit_draft", actor_id, project_id: project_id, work_package_id: work_package_id,
                       procurement_request_id: procurement_request_id, retry_key: retry_key)
      end

      def submit_request(actor_id:, project_id:, work_package_id:, procurement_request_id:, lock_version:, eligible_assignments:, retry_key:)
        request = Net::HTTP::Post.new("/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/submit")
        request.content_type = "application/json"
        request.body = JSON.generate(lock_version: lock_version, eligible_assignments: eligible_assignments)
        signed_request(request, "submit_request", actor_id, project_id: project_id, work_package_id: work_package_id,
                       procurement_request_id: procurement_request_id, retry_key: retry_key)
      end

      def review_detail(actor_id:, project_id:, work_package_id:, procurement_request_id:, may_decide:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/review"
        signed_get(path, "read_review", actor_id, project_id: project_id, work_package_id: work_package_id,
                   procurement_request_id: procurement_request_id, may_decide: may_decide)
      end

      def decide_request(actor_id:, project_id:, work_package_id:, procurement_request_id:, may_decide:, decision:, notification_recipients:, retry_key:, handoff_recipient: nil)
        request = Net::HTTP::Post.new("/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/decision")
        request.content_type = "application/json"
        payload = decision.merge("notification_recipients" => notification_recipients)
        payload["handoff_recipient"] = handoff_recipient if handoff_recipient
        request.body = JSON.generate(payload)
        signed_request(request, "decide_request", actor_id, project_id: project_id, work_package_id: work_package_id,
                       procurement_request_id: procurement_request_id, may_decide: may_decide, retry_key: retry_key)
      end

      def request_revision(actor_id:, project_id:, work_package_id:, procurement_request_id:, revision_number:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/revisions/#{revision_number}"
        signed_get(path, "read_revision", actor_id, project_id: project_id,
                   work_package_id: work_package_id, procurement_request_id: procurement_request_id)
      end

      def request_timeline(actor_id:, project_id:, work_package_id:, procurement_request_id:, may_comment:, before_id:)
        path = "/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/timeline"
        path += "?before_id=#{before_id}" if before_id
        signed_get(path, "read_timeline", actor_id, project_id: project_id, work_package_id: work_package_id,
                   procurement_request_id: procurement_request_id, may_comment: may_comment)
      end

      def add_comment(actor_id:, project_id:, work_package_id:, procurement_request_id:, may_comment:, body:, retry_key:)
        request = Net::HTTP::Post.new("/internal/v1/work-packages/#{work_package_id}/requests/#{procurement_request_id}/comments")
        request.content_type = "application/json"
        request.body = body
        signed_request(request, "add_comment", actor_id, project_id: project_id, work_package_id: work_package_id,
                       procurement_request_id: procurement_request_id, may_comment: may_comment, retry_key: retry_key)
      end

      def prepare_handoff(actor_id:, may_decide:, recipient:, **scope)
        delivery_command("handoff", "prepare_handoff", actor_id, scope, body: { recipient: recipient }, may_decide: may_decide)
      end

      def claim_delivery(actor_id:, event_id:, **scope)
        delivery_command("delivery-events/#{event_id}/claim", "claim_delivery", actor_id, scope)
      end

      def due_delivery_events
        signed_get("/internal/v1/delivery/due", "list_due_deliveries", "delivery-worker")
      end

      def claim_due_delivery(actor_id:, event_id:, **scope)
        delivery_command("delivery-events/#{event_id}/retry-claim", "retry_delivery", actor_id, scope)
      end

      def finish_delivery(actor_id:, attempt_id:, outcome:, **scope)
        delivery_command("delivery-attempts/#{attempt_id}/outcome", "finish_delivery", actor_id, scope, body: { outcome: outcome })
      end

      def list_attachments(actor_id:, revision:, **scope)
        signed_get("#{attachments_path(scope)}?revision=#{revision}", "list_attachments", actor_id, **scope)
      end

      def upload_attachment(actor_id:, stream:, filename:, size_bytes:, body_digest:, lock_version:, retry_key:, **scope)
        request = Net::HTTP::Post.new(attachments_path(scope))
        request.content_type = "application/octet-stream"
        request.content_length = size_bytes
        request.body_stream = stream
        signed_request(request, "upload_attachment", actor_id, body_digest: body_digest, filename: filename,
                       size_bytes: size_bytes, lock_version: lock_version, retry_key: retry_key, **scope)
      end

      def download_attachment(actor_id:, attachment_id:, revision:, **scope, &block)
        request = Net::HTTP::Get.new("#{attachments_path(scope)}/#{attachment_id}?revision=#{revision}")
        signed_request(request, "download_attachment", actor_id, **scope, &block)
      end

      def remove_attachment(actor_id:, attachment_id:, lock_version:, **scope)
        request = Net::HTTP::Delete.new("#{attachments_path(scope)}/#{attachment_id}")
        signed_request(request, "remove_attachment", actor_id, lock_version: lock_version, **scope)
      end

      private

      def read_listing(response)
        raise Unavailable unless response.code == "200"

        payload = JSON.parse(response.body)
        raise Unavailable unless payload.is_a?(Hash) && payload["requests"].is_a?(Array)

        payload
      rescue JSON::ParserError
        raise Unavailable
      end


      def attachments_path(scope)
        "/internal/v1/work-packages/#{scope.fetch(:work_package_id)}/requests/#{scope.fetch(:procurement_request_id)}/attachments"
      end

      def delivery_command(suffix, operation, actor_id, scope, body: nil, **claims)
        prefix = "/internal/v1/work-packages/#{scope.fetch(:work_package_id)}/requests/#{scope.fetch(:procurement_request_id)}"
        request = Net::HTTP::Post.new("#{prefix}/#{suffix}")
        if body
          request.content_type = "application/json"
          request.body = JSON.generate(body)
        end
        signed_request(request, operation, actor_id, **scope, **claims)
      end

      def signed_get(path, operation, actor_id, **scope)
        signed_request(Net::HTTP::Get.new(path), operation, actor_id, **scope)
      end

      def signed_request(request, operation, actor_id, body_digest: nil, **scope)
        key = ENV["MAHABIR_PROCUREMENT_CONTEXT_KEY"]
        source = ENV["MAHABIR_OPENPROJECT_INSTANCE"]
        origin = URI.parse(ENV.fetch("MAHABIR_PROCUREMENT_INTERNAL_ORIGIN", ""))
        raise Unavailable unless key&.match?(/\A[0-9a-f]{64}\z/) && source.present? && valid_origin?(origin)

        request_id = SecureRandom.uuid
        issued_at = Time.now.to_i
        path, query = request.path.split("?", 2)
        claims = {
          iss: "mahabir-openproject", aud: "mahabir-procurement", source: source,
          sub: actor_id.to_s, operation: operation, method: request.method, path: path, query: query.to_s,
          body_sha256: body_digest || Digest::SHA256.hexdigest(request.body.to_s), iat: issued_at, exp: issued_at + 30, jti: request_id,
          **scope
        }
        request["Authorization"] = "Bearer #{JWT.encode(claims, key, 'HS256')}"

        # Disable the environment proxy and automatic retries. This connection only
        # sends the credential to the configured internal origin.
        http = Net::HTTP.new(origin.hostname, origin.port, nil)
        http.use_ssl = origin.scheme == "https"
        http.open_timeout = 2
        http.read_timeout = 3
        http.write_timeout = 3
        http.max_retries = 0
        http.start do |connection|
          if block_given?
            connection.request(request) do |response|
              verify_acknowledgement!(response, request_id)
              yield response
            end
          else
            connection.request(request).tap { |response| verify_acknowledgement!(response, request_id) }
          end
        end
      rescue URI::InvalidURIError, IOError, SystemCallError, SocketError, Timeout::Error, Net::ProtocolError, OpenSSL::SSL::SSLError
        raise Unavailable
      end

      def verify_acknowledgement!(response, request_id)
        raise Unavailable if response.is_a?(Net::HTTPSuccess) && response["X-Request-ID"] != request_id
      end

      def positive_id?(value)
        value.is_a?(Integer) && value.between?(1, 2**63 - 1)
      end

      def valid_origin?(uri)
        uri.is_a?(URI::HTTP) && uri.host.present? && ["", "/"].include?(uri.path) &&
          uri.userinfo.nil? && uri.query.nil? && uri.fragment.nil?
      end
    end
  end
end
