# frozen_string_literal: true

require "net/smtp"
require "open_project/mahabir_procurement/project_requisition"

module OpenProject
  module MahabirProcurement
    class Delivery
      def self.demo_gmail?
        ENV["MAHABIR_DEVELOPMENT_INSTANCE"] == "true" &&
          (ENV["MAHABIR_DEMO_GMAIL_USER"].present? || ENV["MAHABIR_DEMO_GMAIL_APP_PASSWORD"].present?)
      end

      def self.demo_gmail_ready?
        ENV["MAHABIR_DEMO_GMAIL_USER"].to_s.match?(/\A[a-z0-9.]+@gmail\.com\z/i) &&
          ENV["MAHABIR_DEMO_GMAIL_APP_PASSWORD"].to_s.delete(" ").match?(/\A[a-z0-9]{16}\z/i) &&
          ENV["MAHABIR_PROCUREMENT_MAILBOX"].present?
      end

      def initialize(client, scope, request_url)
        @client = client
        @scope = scope
        @request_url = request_url
      end

      def deliver_event(event_id, automatic: false)
        response = if automatic
                     @client.claim_due_delivery(**@scope, event_id: event_id)
                   else
                     @client.claim_delivery(**@scope, event_id: event_id)
                   end
        claim = read_result(response)
        result = { "status" => claim.fetch("status"), "outcome" => claim.fetch("outcomes").first }
        claim.fetch("attempts").each do |attempt|
          outcome = send_message(attempt)
          result = read_result(@client.finish_delivery(**@scope, attempt_id: attempt.fetch("id"), outcome: outcome))
        end
        result
      rescue InternalClient::Unavailable, JSON::ParserError
        Rails.logger.warn("Procurement email delivery outcome could not be confirmed")
        { "outcome" => "unknown" }
      end

      private

      def read_result(response)
        raise InternalClient::Unavailable unless response.code == "200"

        JSON.parse(response.body)
      end

      def send_message(attempt)
        return "failed" unless @request_url

        package = WorkPackage.find_by(id: @scope.fetch(:work_package_id), project_id: @scope.fetch(:project_id))
        return "failed" unless package

        attempt = attempt.merge("project_name" => package.project.name)
        if attempt["purpose"] == "procurement_handoff"
          form = ProjectRequisition.new(package, @scope.fetch(:procurement_request_id), attempt)
          attempt = attempt.merge("requisition" => form.attachment)
        end
        delivery = ProcurementMailer.workflow(attempt, @scope.fetch(:procurement_request_id), @request_url)
        message = delivery.message
        return "failed" unless message.perform_deliveries && message.delivery_method.is_a?(Mail::SMTP)

        if attempt["purpose"] == "procurement_handoff" && self.class.demo_gmail?
          return "failed" unless self.class.demo_gmail_ready? && attempt["recipient"] == ENV["MAHABIR_PROCUREMENT_MAILBOX"]

          configure_demo_gmail(message)
        end
        message.raise_delivery_errors = true
        message.delivery_method.settings.merge!(open_timeout: 3, read_timeout: 5)
        delivery.deliver_now
        "accepted"
      rescue ProjectRequisition::GenerationError
        Rails.logger.error("Could not generate the procurement handoff document")
        "failed"
      rescue Net::OpenTimeout, SocketError, Errno::ECONNREFUSED
        "retryable_failure"
      rescue Net::SMTPAuthenticationError, Net::SMTPSyntaxError, Net::SMTPFatalError
        "failed"
      rescue StandardError
        # A dropped SMTP connection or missing acknowledgement may follow acceptance.
        "unknown"
      end

      def configure_demo_gmail(message)
        sender = ENV.fetch("MAHABIR_DEMO_GMAIL_USER")
        message.from = sender
        message.delivery_method.settings.merge!(
          address: "smtp.gmail.com", port: 587, domain: "gmail.com",
          user_name: sender, password: ENV.fetch("MAHABIR_DEMO_GMAIL_APP_PASSWORD").delete(" "),
          authentication: :plain, tls: false, ssl: false, enable_starttls_auto: false,
          enable_starttls: :always, openssl_verify_mode: "peer"
        )
      end
    end
  end
end
