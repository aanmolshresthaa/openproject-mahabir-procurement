# frozen_string_literal: true

module OpenProject
  module MahabirProcurement
    class ProcurementMailer < ActionMailer::Base
      default from: -> { Setting.mail_from }

      SUBJECTS = {
        "review_required" => "Review required",
        "final_approval_required" => "Final approval required",
        "changes_requested" => "Changes requested",
        "request_rejected" => "Request rejected",
        "procurement_handoff" => "Approved procurement request"
      }.freeze

      def workflow(attempt, request_id, request_url)
        @instruction = SUBJECTS.fetch(attempt.fetch("purpose"))
        @revision = attempt.fetch("revision_number")
        @snapshot = attempt.fetch("snapshot")
        @reason = attempt["reason"]
        @request_url = request_url
        mail(to: attempt.fetch("recipient"), subject: "[Procurement] #{@instruction} · ##{request_id}, revision #{@revision}")
      end
    end
  end
end
