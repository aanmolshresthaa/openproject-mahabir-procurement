# frozen_string_literal: true

require "open_project/mahabir_procurement/internal_client"
require "open_project/mahabir_procurement/delivery"

module OpenProject
  module MahabirProcurement
    class DeliveryWorker
      POLL_SECONDS = 10

      def initialize
        @client = InternalClient.new
      end

      def run
        loop do
          Rails.application.executor.wrap { poll }
          sleep POLL_SECONDS
        end
      end

      def poll
        response = @client.due_delivery_events
        raise InternalClient::Unavailable unless response.code == "200"

        JSON.parse(response.body).fetch("events").each do |event|
          scope = event.slice("actor_id", "project_id", "work_package_id", "procurement_request_id").symbolize_keys
          package = WorkPackage.find_by(id: scope.fetch(:work_package_id), project_id: scope.fetch(:project_id))
          Delivery.new(@client, scope, request_url(package, scope)).deliver_event(event.fetch("event_id"), automatic: true)
        end
      rescue InternalClient::Unavailable, JSON::ParserError, ActiveRecord::ConnectionNotEstablished
        Rails.logger.warn("Procurement delivery worker could not complete its poll")
      end

      private

      def request_url(package, scope)
        return unless package

        url = Rails.application.routes.url_helpers.project_work_package_url(
          package.project, package, host: Setting.host_name, protocol: Setting.protocol
        )
        "#{url}/procurement?procurement_request_id=#{scope.fetch(:procurement_request_id)}"
      end
    end
  end
end
