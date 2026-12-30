# frozen_string_literal: true

require "bigdecimal"
require "open_project/mahabir_procurement/project_requisition"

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

      ROLES = { "requester" => "Requester", "reviewer" => "Reviewer", "final_approver" => "Final approver" }.freeze

      def workflow(attempt, request_id, request_url)
        purpose = attempt.fetch("purpose")
        @instruction = SUBJECTS.fetch(purpose)
        @revision = attempt.fetch("revision_number")
        @request_id = request_id
        @request_url = request_url
        snapshot = attempt.fetch("snapshot")
        items = snapshot.fetch("items")
        @lines = items.map { |item| item_details(item) }
        @total = snapshot["estimated_total"].present? ? "NPR #{npr(snapshot['estimated_total'])}" : "Pending (missing rates)"
        @reason = attempt["reason"] if %w[changes_requested request_rejected].include?(purpose)
        @people = participants(attempt["participants"] || attempt["signoffs"] || [])

        if purpose == "procurement_handoff"
          @form = attempt.fetch("requisition")
          attachments[@form.fetch(:filename)] = { mime_type: ProjectRequisition::MIME, content: @form.fetch(:bytes) }
          @heading = @form.fetch(:heading)
          subject = "#{@heading} | Approved requisition #{@form.fetch(:reference)} · Rev #{@revision}"
        else
          description = snapshot["title"].presence || items.first.fetch("description")
          @heading = [attempt.fetch("project_name"), description].map(&:squish).join(" — ")
          subject = "#{@heading} | #{@instruction} · PR-#{request_id} · Rev #{@revision}"
        end
        mail(to: attempt.fetch("recipient"), subject: subject)
      end

      private

      def participants(people)
        users = User.where(id: people.pluck("user_id").uniq).index_by(&:id)
        ROLES.each_with_object({}) do |(stage, label), result|
          ids = people.select { |person| person["stage"] == stage }.pluck("user_id").uniq
          next if ids.empty?

          result[label] = ids.map { |id| users[id]&.name || "User ##{id}" }.join(", ")
        end
      end

      def item_details(item)
        quantity = BigDecimal(item.fetch("quantity").to_s)
        rate = item["estimated_unit_rate"]
        amount = quantity * BigDecimal(rate.to_s) if rate.present?
        { description: item.fetch("description"), note: item["note"],
          quantity: "#{quantity.to_s('F').delete_suffix('.0')} #{item.fetch('unit')}",
          rate: npr(rate), amount: npr(amount) }
      end

      # Keep the submitted total, which is rounded once after summing all lines.
      def npr(value)
        return "Pending" if value.blank?

        rounded = BigDecimal(value.to_s).round(2, BigDecimal::ROUND_HALF_UP)
        whole, fraction = rounded.to_s("F").split(".")
        if whole.size > 3
          groups = whole[0...-3].reverse.scan(/\d{1,2}/).join(",").reverse
          whole = "#{groups},#{whole[-3..]}"
        end
        "#{whole}.#{fraction.ljust(2, '0')}"
      end
    end
  end
end
